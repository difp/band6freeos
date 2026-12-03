/*
 * Minimal host-side BLE controller driver over CMI.
 * See ble_hci.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_hci.h"

#include <string.h>

#define BLE_HCI_DEFAULT_POLL_LIMIT 100000u

/* The factory controller drops back-to-back frames, so the real driver lets
 * it drain between commands.  The offline rehearsal feeds pre-built events
 * from a model and has an instruction budget instead of wall-clock time, so
 * it compiles the gap out. */
#ifdef OS_MODEL
#define BLE_HCI_CMD_GAP 0u
#else
#define BLE_HCI_CMD_GAP 1000000u
#endif

static int send_cmd(ble_hci_t *b, uint16_t opcode,
                    const uint8_t *params, uint16_t len)
{
    size_t n;
    int rc;

    if (len > BLE_HCI_MAX_PARAMS)
        return -1;
#ifdef BLE_HCI_TX_H4
    n = cmi_pack_h4_cmd(opcode, params, len, b->tx_frame,
                        sizeof(b->tx_frame));
#else
    n = cmi_pack_cmd(opcode, 0, params, len, b->tx_frame,
                     sizeof(b->tx_frame));
#endif
    if (n == 0)
        return -1;
    b->tx_frame_len = (uint16_t)n;
    /* Let the controller finish the previous command before the next frame
     * lands in the ring; this CMAC consumes but drops back-to-back frames. */
    for (volatile uint32_t d = 0; d < BLE_HCI_CMD_GAP; d++)
        ;
    rc = cmi_write(&b->cmi, b->tx_frame, b->tx_frame_len, NULL, NULL);
    if (rc < 0)
        return -1;
    b->pending_opcode = opcode;
    return 0;
}

static int settled(const ble_hci_t *b)
{
    return b->state == BLE_HCI_READY ||
           b->state == BLE_HCI_ADVERTISING ||
           b->state == BLE_HCI_SCANNING ||
           b->state == BLE_HCI_CONNECTED;
}

/* Commands that may also be acknowledged with Command Status 0. */
static int completes_on_status(uint16_t opcode)
{
    switch (opcode) {
    case BLE_HCI_OP_LE_SET_EVENT_MASK:
    case BLE_HCI_OP_LE_SET_RANDOM_ADDR:
    case BLE_HCI_OP_LE_SET_ADV_PARAMS:
    case BLE_HCI_OP_LE_SET_ADV_DATA:
    case BLE_HCI_OP_LE_SET_SCAN_RSP:
    case BLE_HCI_OP_LE_SET_ADV_ENABLE:
    case BLE_HCI_OP_LE_SET_SCAN_PARAMS:
    case BLE_HCI_OP_LE_SET_SCAN_ENABLE:
    case BLE_HCI_OP_LE_SET_EXT_ADV_PARAMS:
    case BLE_HCI_OP_LE_SET_EXT_ADV_DATA:
    case BLE_HCI_OP_LE_SET_EXT_SCAN_RSP:
    case BLE_HCI_OP_LE_SET_EXT_ADV_ENABLE:
    case BLE_HCI_OP_LE_SET_EXT_SCAN_PARAMS:
    case BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE:
        return 1;
    default:
        return 0;
    }
}

/* Finish the running procedure. */
static void seq_done(ble_hci_t *b, enum ble_hci_state state)
{
    b->pending_opcode = 0;
    b->seq = BLE_HCI_SEQ_NONE;
    b->state = state;
}

/* Legacy advertising: strictly serial, one outstanding command. */
static int seq_advance_adv(ble_hci_t *b, uint16_t completed)
{
    uint8_t p[BLE_HCI_MAX_PARAMS];

    switch (completed) {
    case BLE_HCI_OP_LE_SET_EVENT_MASK:
        /* Bits 0..4: Connection Complete, Advertising Report, Connection
         * Update, Read Remote Features, LTK Request.  Stock 0x13d300 sends
         * the same low byte 0x1f. */
        if (send_cmd(b, BLE_HCI_OP_LE_SET_RANDOM_ADDR, b->bd_addr, 6) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_RANDOM_ADDR;
        return 0;

    case BLE_HCI_OP_LE_SET_RANDOM_ADDR:
        memset(p, 0, sizeof(p));
        p[0] = 0xA0; p[1] = 0x00;      /* min interval 100 ms */
        p[2] = 0xA0; p[3] = 0x00;      /* max interval 100 ms */
        p[4] = 0x00;                   /* ADV_IND */
        p[5] = 0x01;                   /* random address */
        p[6] = 0x00;                   /* public peer address */
        /* p[7..12] peer address stays zero */
        p[13] = 0x07;                  /* all three primary channels */
        p[14] = 0x00;                  /* accept any */
        /* p[15] reserved: stock also sends 16 bytes for this command. */
        if (send_cmd(b, BLE_HCI_OP_LE_SET_ADV_PARAMS, p, 16) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_ADV_PARAMS;
        return 0;

    case BLE_HCI_OP_LE_SET_ADV_PARAMS:
        memset(p, 0, sizeof(p));
        p[0] = b->adv_len;
        memcpy(p + 1, b->adv_data, BLE_HCI_ADV_DATA);
        if (send_cmd(b, BLE_HCI_OP_LE_SET_ADV_DATA, p, 32) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_ADV_DATA;
        return 0;

    case BLE_HCI_OP_LE_SET_ADV_DATA:
        memset(p, 0, sizeof(p));
        p[0] = b->scan_len;
        memcpy(p + 1, b->scan_data, BLE_HCI_ADV_DATA);
        if (send_cmd(b, BLE_HCI_OP_LE_SET_SCAN_RSP, p, 32) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_SCAN_RSP;
        return 0;

    case BLE_HCI_OP_LE_SET_SCAN_RSP:
        p[0] = 0x01;
        if (send_cmd(b, BLE_HCI_OP_LE_SET_ADV_ENABLE, p, 1) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_ADV_ENABLE;
        return 0;

    case BLE_HCI_OP_LE_SET_ADV_ENABLE:
        b->ext_adv = 0;
        seq_done(b, BLE_HCI_ADVERTISING);
        return 0;

    default:
        return 0;
    }
}

/* Legacy scanning: parameters, then enable. */
static int seq_advance_scan(ble_hci_t *b, uint16_t completed)
{
    uint8_t p[8];

    switch (completed) {
    case BLE_HCI_OP_LE_SET_SCAN_PARAMS:
        p[0] = 0x01;                   /* enable */
        p[1] = b->filter_dup;
        if (send_cmd(b, BLE_HCI_OP_LE_SET_SCAN_ENABLE, p, 2) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_SCAN_ENABLE;
        return 0;

    case BLE_HCI_OP_LE_SET_SCAN_ENABLE:
        if (b->state == BLE_HCI_WAIT_SCAN_DISABLE)
            seq_done(b, BLE_HCI_READY);
        else {
            b->ext_scan = 0;
            seq_done(b, BLE_HCI_SCANNING);
        }
        return 0;

    default:
        return 0;
    }
}

/* Extended advertising: parameters, data, scan response, enable. */
static int seq_advance_ext_adv(ble_hci_t *b, uint16_t completed)
{
    uint8_t p[BLE_HCI_MAX_PARAMS];
    uint16_t n;

    switch (completed) {
    case BLE_HCI_OP_LE_SET_EXT_ADV_PARAMS:
        memset(p, 0, 4);
        p[0] = 0x00;                   /* advertising handle */
        p[1] = 0x03;                   /* complete data, no fragment pref */
        p[2] = 0x00;
        p[3] = (uint8_t)b->ext_adv_len;
        if (b->ext_adv_len != 0)
            memcpy(p + 4, b->ext_adv_data, b->ext_adv_len);
        if (send_cmd(b, BLE_HCI_OP_LE_SET_EXT_ADV_DATA, p,
                     (uint16_t)(4u + b->ext_adv_len)) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_EXT_ADV_DATA;
        return 0;

    case BLE_HCI_OP_LE_SET_EXT_ADV_DATA:
        memset(p, 0, 4);
        p[0] = 0x00;
        p[1] = 0x03;
        p[2] = 0x00;
        p[3] = (uint8_t)b->ext_scan_len;
        if (b->ext_scan_len != 0)
            memcpy(p + 4, b->ext_scan_data, b->ext_scan_len);
        if (send_cmd(b, BLE_HCI_OP_LE_SET_EXT_SCAN_RSP, p,
                     (uint16_t)(4u + b->ext_scan_len)) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_EXT_SCAN_RSP;
        return 0;

    case BLE_HCI_OP_LE_SET_EXT_SCAN_RSP:
        /* enable, one set, handle, duration 0, max events 0 */
        p[0] = 0x01;
        p[1] = 0x01;
        p[2] = 0x00;
        p[3] = 0x00; p[4] = 0x00;
        p[5] = 0x00;
        n = 6;
        if (send_cmd(b, BLE_HCI_OP_LE_SET_EXT_ADV_ENABLE, p, n) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_EXT_ADV_ENABLE;
        return 0;

    case BLE_HCI_OP_LE_SET_EXT_ADV_ENABLE:
        b->ext_adv = 1;
        seq_done(b, BLE_HCI_ADVERTISING);
        return 0;

    default:
        return 0;
    }
}

/* Extended scanning: parameters, then enable. */
static int seq_advance_ext_scan(ble_hci_t *b, uint16_t completed)
{
    uint8_t p[8];

    switch (completed) {
    case BLE_HCI_OP_LE_SET_EXT_SCAN_PARAMS:
        p[0] = 0x01;                   /* enable */
        p[1] = b->filter_dup;
        p[2] = 0x00; p[3] = 0x00;      /* duration */
        p[4] = 0x00; p[5] = 0x00;      /* period */
        if (send_cmd(b, BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE, p, 6) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_EXT_SCAN_ENABLE;
        return 0;

    case BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE:
        if (b->state == BLE_HCI_WAIT_SCAN_DISABLE)
            seq_done(b, BLE_HCI_READY);
        else {
            b->ext_scan = 1;
            seq_done(b, BLE_HCI_SCANNING);
        }
        return 0;

    default:
        return 0;
    }
}

static int seq_advance_probe(ble_hci_t *b, uint16_t completed)
{
    (void)completed;
    if (send_cmd(b, BLE_HCI_OP_LE_READ_BUFFER, NULL, 0) != 0)
        return -1;
    b->state = BLE_HCI_WAIT_LE_BUFFER;
    return 0;
}

/* Send the command that follows `completed`. */
static int seq_advance(ble_hci_t *b, uint16_t completed)
{
    switch (b->seq) {
    case BLE_HCI_SEQ_ADV:
        return seq_advance_adv(b, completed);
    case BLE_HCI_SEQ_SCAN:
        return seq_advance_scan(b, completed);
    case BLE_HCI_SEQ_EXT_ADV:
        return seq_advance_ext_adv(b, completed);
    case BLE_HCI_SEQ_EXT_SCAN:
        return seq_advance_ext_scan(b, completed);
    case BLE_HCI_SEQ_PROBE:
        return seq_advance_probe(b, completed);
    default:
        return 0;
    }
}

static void ble_hci_reset_state(ble_hci_t *b)
{
    memset(b, 0, sizeof(*b));
    cmi_stream_init(&b->rx);
    b->state = BLE_HCI_IDLE;
    b->seq = BLE_HCI_SEQ_NONE;
    b->max_polls = BLE_HCI_DEFAULT_POLL_LIMIT;
}

int ble_hci_init(ble_hci_t *b, cmi_mbox_t *out, cmi_mbox_t *in)
{
    if (b == NULL || out == NULL || in == NULL)
        return -1;
    ble_hci_reset_state(b);
    cmi_init(&b->cmi, out, in);
    return 0;
}

int ble_hci_attach(ble_hci_t *b, cmi_mbox_t *out, cmi_mbox_t *in)
{
    if (b == NULL || out == NULL || in == NULL)
        return -1;
    ble_hci_reset_state(b);
    if (out->magic != CMI_MBOX_MAGIC)
        cmi_ring_init(out);
    cmi_attach(&b->cmi, out, in);
    return 0;
}

int ble_hci_start(ble_hci_t *b)
{
    if (b == NULL || b->state != BLE_HCI_IDLE)
        return -1;
    if (send_cmd(b, BLE_HCI_OP_RESET, NULL, 0) != 0)
        return -1;
    b->state = BLE_HCI_WAIT_RESET;
    return 0;
}

/* Warm handoff: the controller is already initialised (a real CMAC reset is
 * not possible from the host side) and the factory image does not implement
 * the generic Reset/Read Version/Read BD_ADDR commands.  Adopt a static
 * random address and go straight to the LE advertising sequence, which is
 * exactly the command set the stock host uses. */
int ble_hci_warm_ready(ble_hci_t *b, const uint8_t addr[6])
{
    if (b == NULL || addr == NULL || b->state != BLE_HCI_IDLE)
        return -1;
    memcpy(b->bd_addr, addr, 6);
    b->state = BLE_HCI_READY;
    return 0;
}

int ble_hci_probe_caps(ble_hci_t *b)
{
    if (b == NULL || b->state != BLE_HCI_READY)
        return -1;
    b->caps_valid = 0;
    b->caps_status = 0xFFu;
    b->seq = BLE_HCI_SEQ_PROBE;
    if (send_cmd(b, BLE_HCI_OP_LE_READ_FEATURES, NULL, 0) != 0) {
        b->seq = BLE_HCI_SEQ_NONE;
        return -1;
    }
    b->state = BLE_HCI_WAIT_LE_FEATURES;
    return 0;
}

void ble_hci_set_acl_handler(ble_hci_t *b,
                             int (*cb)(void *arg, const uint8_t *pkt,
                                       uint16_t len),
                             void *arg)
{
    if (b == NULL)
        return;
    b->acl_cb = cb;
    b->acl_arg = arg;
}

int ble_hci_advertise(ble_hci_t *b,
                      const uint8_t *adv, uint8_t adv_len,
                      const uint8_t *scan, uint8_t scan_len)
{
    uint8_t mask[8] = { 0x1F, 0, 0, 0, 0, 0, 0, 0 };

    if (b == NULL || b->state != BLE_HCI_READY)
        return -1;
    if (adv_len > BLE_HCI_ADV_DATA || scan_len > BLE_HCI_ADV_DATA)
        return -1;
    if ((adv == NULL && adv_len != 0) || (scan == NULL && scan_len != 0))
        return -1;

    memset(b->adv_data, 0, sizeof(b->adv_data));
    memset(b->scan_data, 0, sizeof(b->scan_data));
    if (adv_len != 0)
        memcpy(b->adv_data, adv, adv_len);
    if (scan_len != 0)
        memcpy(b->scan_data, scan, scan_len);
    b->adv_len = adv_len;
    b->scan_len = scan_len;
    b->adv_reports = 0;
    b->scan_responses = 0;
    b->seq = BLE_HCI_SEQ_ADV;

    if (send_cmd(b, BLE_HCI_OP_LE_SET_EVENT_MASK, mask, sizeof(mask)) != 0) {
        b->seq = BLE_HCI_SEQ_NONE;
        return -1;
    }
    b->state = BLE_HCI_WAIT_EVENT_MASK;
    return 0;
}

int ble_hci_scan(ble_hci_t *b, int active, int filter_duplicates)
{
    uint8_t p[7];

    if (b == NULL || b->state != BLE_HCI_READY)
        return -1;
    b->active_scan = active ? 1u : 0u;
    b->filter_dup = filter_duplicates ? 1u : 0u;
    b->adv_reports = 0;
    b->scan_responses = 0;
    b->seq = BLE_HCI_SEQ_SCAN;

    memset(p, 0, sizeof(p));
    p[0] = b->active_scan;             /* scan type */
    p[1] = 0xA0; p[2] = 0x00;          /* interval 100 ms */
    p[3] = 0x50; p[4] = 0x00;          /* window 50 ms */
    p[5] = 0x00;                       /* public own address */
    p[6] = 0x00;                       /* accept all */
    if (send_cmd(b, BLE_HCI_OP_LE_SET_SCAN_PARAMS, p, sizeof(p)) != 0) {
        b->seq = BLE_HCI_SEQ_NONE;
        return -1;
    }
    b->state = BLE_HCI_WAIT_SCAN_PARAMS;
    return 0;
}

int ble_hci_ext_advertise(ble_hci_t *b,
                          const uint8_t *adv, uint16_t adv_len,
                          const uint8_t *scan, uint16_t scan_len)
{
    uint8_t p[25];
    uint16_t props;

    if (b == NULL || b->state != BLE_HCI_READY)
        return -1;
    if (adv_len > BLE_HCI_EXT_ADV_DATA || scan_len > BLE_HCI_EXT_ADV_DATA)
        return -1;
    if ((adv == NULL && adv_len != 0) || (scan == NULL && scan_len != 0))
        return -1;
    if (b->caps_valid && !ble_hci_ext_supported(b))
        return -2;

    memset(b->ext_adv_data, 0, sizeof(b->ext_adv_data));
    memset(b->ext_scan_data, 0, sizeof(b->ext_scan_data));
    if (adv_len != 0)
        memcpy(b->ext_adv_data, adv, adv_len);
    if (scan_len != 0)
        memcpy(b->ext_scan_data, scan, scan_len);
    b->ext_adv_len = adv_len;
    b->ext_scan_len = scan_len;
    b->adv_reports = 0;
    b->scan_responses = 0;
    b->seq = BLE_HCI_SEQ_EXT_ADV;

    /* A legacy PDU (both payloads fit 31 bytes) maps to ADV_IND:
     * connectable + scannable.  An extended PDU cannot be both, and the
     * band has to stay connectable, so only the connectable bit is set. */
    if (adv_len <= BLE_HCI_ADV_DATA && scan_len <= BLE_HCI_ADV_DATA)
        props = 0x0013;                /* connectable + scannable + legacy */
    else
        props = 0x0041;                /* connectable + include TX power */

    memset(p, 0, sizeof(p));
    p[0] = 0x00;                       /* handle */
    p[1] = (uint8_t)(props & 0xFFu);
    p[2] = (uint8_t)(props >> 8);
    p[3] = 0xA0; p[4] = 0x00; p[5] = 0x00;   /* primary interval 100 ms */
    p[6] = 0xA0; p[7] = 0x00; p[8] = 0x00;
    p[9] = 0x07;                       /* all primary channels */
    p[10] = 0x00;                      /* public own address (BD_ADDR) */
    p[11] = 0x00;                      /* public peer */
    /* p[12..17] peer address zero */
    p[18] = 0x00;                      /* accept all */
    p[19] = 0x7F;                      /* TX power: no preference */
    p[20] = 0x01;                      /* primary PHY: LE 1M */
    p[21] = 0x00;                      /* secondary max skip */
    p[22] = 0x01;                      /* secondary PHY: LE 1M */
    p[23] = 0x00;                      /* SID */
    p[24] = 0x00;                      /* scan request notifications off */
    if (send_cmd(b, BLE_HCI_OP_LE_SET_EXT_ADV_PARAMS, p, sizeof(p)) != 0) {
        b->seq = BLE_HCI_SEQ_NONE;
        return -1;
    }
    b->state = BLE_HCI_WAIT_EXT_ADV_PARAMS;
    return 0;
}

int ble_hci_ext_scan(ble_hci_t *b, int active, int filter_duplicates)
{
    uint8_t p[8];

    if (b == NULL || b->state != BLE_HCI_READY)
        return -1;
    if (b->caps_valid && !ble_hci_ext_supported(b))
        return -2;
    b->active_scan = active ? 1u : 0u;
    b->filter_dup = filter_duplicates ? 1u : 0u;
    b->adv_reports = 0;
    b->scan_responses = 0;
    b->seq = BLE_HCI_SEQ_EXT_SCAN;

    p[0] = 0x00;                       /* public own address */
    p[1] = 0x00;                       /* accept all */
    p[2] = 0x01;                       /* scan one PHY: LE 1M */
    p[3] = b->active_scan;             /* scan type */
    p[4] = 0xA0; p[5] = 0x00;          /* interval 100 ms */
    p[6] = 0x50; p[7] = 0x00;          /* window 50 ms */
    if (send_cmd(b, BLE_HCI_OP_LE_SET_EXT_SCAN_PARAMS, p, sizeof(p)) != 0) {
        b->seq = BLE_HCI_SEQ_NONE;
        return -1;
    }
    b->state = BLE_HCI_WAIT_EXT_SCAN_PARAMS;
    return 0;
}

int ble_hci_stop_scan(ble_hci_t *b)
{
    uint8_t p[6];

    if (b == NULL || b->state != BLE_HCI_SCANNING)
        return -1;
    memset(p, 0, sizeof(p));
    p[0] = 0x00;                       /* disable */
    p[1] = 0x00;                       /* filter duplicates: off */
    if (b->ext_scan) {
        if (send_cmd(b, BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE, p, 6) != 0)
            return -1;
        b->seq = BLE_HCI_SEQ_EXT_SCAN;
    } else {
        if (send_cmd(b, BLE_HCI_OP_LE_SET_SCAN_ENABLE, p, 2) != 0)
            return -1;
        b->seq = BLE_HCI_SEQ_SCAN;
    }
    b->state = BLE_HCI_WAIT_SCAN_DISABLE;
    return 0;
}

static int record_report(ble_hci_t *b, uint8_t event_type, uint16_t ext_type,
                         uint8_t addr_type, const uint8_t *addr,
                         const uint8_t *data, uint8_t data_len, int8_t rssi,
                         int ext)
{
    uint8_t n = data_len;

    b->adv_reports++;
    b->last_report_ext = ext ? 1u : 0u;
    b->last_adv_type = event_type;
    b->last_adv_events = ext_type;
    b->last_adv_addr_type = addr_type;
    memcpy(b->last_adv_addr, addr, sizeof(b->last_adv_addr));
    b->last_adv_rssi = rssi;
    if (n > BLE_HCI_ADV_DATA)
        n = BLE_HCI_ADV_DATA;
    b->last_adv_data_len = n;
    memcpy(b->last_adv_data, data, n);

    if (ext ? (ext_type & 0x0008u) != 0 : event_type == 0x04u)
        b->scan_responses++;
    return 0;
}

static int handle_le_meta(ble_hci_t *b, const cmi_event_t *ev)
{
    cmi_le_meta_t meta;
    cmi_le_conn_complete_t cc;
    cmi_le_adv_report_t rep;
    cmi_le_ext_adv_report_t ext;

    if (cmi_le_meta_parse(ev, &meta) != 0)
        return -1;

    /* Events are only meaningful once advertising or scanning is running.
     * Anything queued before that is stale and is ignored. */
    if (b->state != BLE_HCI_ADVERTISING && b->state != BLE_HCI_CONNECTED &&
        b->state != BLE_HCI_SCANNING)
        return 0;

    if (meta.code == CMI_LE_CONN_COMPLETE) {
        if (cmi_le_conn_complete_parse(&meta, &cc) != 0)
            return -1;
        b->conn_handle = cc.handle;
        b->conn_role = cc.role;
        b->conn_peer_addr_type = cc.peer_addr_type;
        memcpy(b->conn_peer_addr, cc.peer_addr, sizeof(b->conn_peer_addr));
        b->conn_interval = cc.interval;
        b->conn_latency = cc.latency;
        b->conn_timeout = cc.timeout;
        b->conn_clock_accuracy = cc.clock_accuracy;
        if (cc.status == 0) {
            b->pending_opcode = 0;
            b->state = BLE_HCI_CONNECTED;
        }
        return 0;
    }

    if (meta.code == CMI_LE_ADV_REPORT) {
        if (cmi_le_adv_report_parse(&meta, &rep) != 0)
            return -1;
        return record_report(b, rep.event_type, 0, rep.addr_type, rep.addr,
                             rep.data, rep.data_len, rep.rssi, 0);
    }

    if (meta.code == CMI_LE_EXT_ADV_REPORT) {
        if (cmi_le_ext_adv_report_parse(&meta, 0, &ext) != 0)
            return -1;
        b->last_adv_phy = ext.primary_phy;
        b->last_adv_sid = ext.sid;
        b->last_adv_tx_power = ext.tx_power;
        return record_report(b, 0, ext.event_type, ext.addr_type, ext.addr,
                             ext.data, ext.data_len, ext.rssi, 1);
    }

    return 0;
}

static int handle_event(ble_hci_t *b, const cmi_event_t *ev)
{
    cmi_cmd_complete_t cc;

    if (ev->code == CMI_EVT_LE_META)
        return handle_le_meta(b, ev);

    if (ev->code == 0x05) {            /* Disconnect Complete */
        uint16_t handle;

        /* A warm controller can flush the stock link's teardown after the
         * new host attaches.  It is not our connection: only a disconnect
         * while CONNECTED may change state. */
        if (b->state != BLE_HCI_CONNECTED)
            return 0;
        if (ev->plen < 4)
            return -1;
        handle = (uint16_t)((uint16_t)ev->params[1] |
                            ((uint16_t)ev->params[2] << 8));
        if (handle != b->conn_handle)
            return 0;
        b->last_disconn_reason = ev->params[3];
        b->disconnects++;
        b->pending_opcode = 0;
        b->seq = BLE_HCI_SEQ_NONE;
        b->conn_handle = 0;
        b->state = BLE_HCI_READY;
        return 0;
    }

    if (ev->code == 0x10) {          /* vendor one-byte status event */
        if (ev->plen < 1)
            return -1;
        b->last_status = ev->params[0];
        if (b->last_status != 0) {
            b->state = BLE_HCI_ERROR;
            return -1;
        }
        if (b->pending_opcode != 0 &&
            completes_on_status(b->pending_opcode))
            return seq_advance(b, b->pending_opcode);
        return 0;
    }

    if (ev->code == 0x0Fu) {          /* Command Status */
        uint16_t opcode;
        uint8_t status;

        if (ev->plen < 4)
            return -1;
        status = ev->params[0];
        opcode = (uint16_t)((uint16_t)ev->params[2] |
                            ((uint16_t)ev->params[3] << 8));
        if (opcode != b->pending_opcode)
            return 0;
        if (status != 0) {
            b->last_status = status;
            b->state = BLE_HCI_ERROR;
            return -1;
        }
        if (completes_on_status(opcode))
            return seq_advance(b, opcode);
        return 0;
    }

    if (ev->code != 0x0Eu)           /* not Command Complete */
        return 0;

    if (cmi_cmd_complete_parse(ev, &cc) != 0)
        return -1;
    if (cc.opcode != b->pending_opcode)
        return 0;                    /* stale response, ignore */

    b->last_status = cc.status;
    if (cc.status != 0) {
        /* A controller may legitimately not implement the optional
         * capability reads.  Report that instead of killing the link. */
        if (b->seq == BLE_HCI_SEQ_PROBE) {
            b->caps_valid = 0;
            b->caps_status = cc.status;
            seq_done(b, BLE_HCI_READY);
            return 0;
        }
        b->state = BLE_HCI_ERROR;
        return -1;
    }

    switch (cc.opcode) {
    case BLE_HCI_OP_RESET:
        if (send_cmd(b, BLE_HCI_OP_READ_VERSION, NULL, 0) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_VERSION;
        return 0;
    case BLE_HCI_OP_READ_VERSION:
        if (cc.params_len < 9)
            return -1;
        memcpy(b->version, cc.params + 1, sizeof(b->version));
        if (send_cmd(b, BLE_HCI_OP_READ_BD_ADDR, NULL, 0) != 0)
            return -1;
        b->state = BLE_HCI_WAIT_ADDR;
        return 0;
    case BLE_HCI_OP_READ_BD_ADDR:
        if (cc.params_len < 7)
            return -1;
        memcpy(b->bd_addr, cc.params + 1, sizeof(b->bd_addr));
        b->pending_opcode = 0;
        b->state = BLE_HCI_READY;
        return 0;
    case BLE_HCI_OP_LE_READ_FEATURES:
        if (cc.params_len < 9)
            return -1;
        memcpy(b->le_features, cc.params + 1, sizeof(b->le_features));
        return seq_advance(b, cc.opcode);
    case BLE_HCI_OP_LE_READ_BUFFER:
        if (cc.params_len < 5)
            return -1;
        b->le_acl_mtu = (uint16_t)((uint16_t)cc.params[1] |
                                   ((uint16_t)cc.params[2] << 8));
        b->le_max_pkt = cc.params[3];
        b->le_num_pkts = cc.params[4];
        b->caps_valid = 1;
        b->caps_status = 0;
        seq_done(b, BLE_HCI_READY);
        return 0;
    default:
        return seq_advance(b, cc.opcode);
    }
}

int ble_hci_poll(ble_hci_t *b)
{
    int rc;

    if (b == NULL)
        return -1;
    /* READY has no asynchronous traffic yet; ADVERTISING, SCANNING and
     * CONNECTED still need to drain LE Meta events. */
    if (b->state == BLE_HCI_READY)
        return 1;
    if (b->state == BLE_HCI_ERROR)
        return -1;
    /* max_polls is a procedure budget, not a lifetime limit: once the
     * controller is advertising or scanning, polling must stay possible. */
    if (!settled(b) && ++b->polls > b->max_polls) {
        b->state = BLE_HCI_ERROR;
        return -1;
    }

    cmi_pump(&b->cmi);
    for (;;) {
        rc = cmi_stream_pump(&b->cmi, &b->rx);
        if (rc < 0) {
            b->state = BLE_HCI_ERROR;
            return -1;
        }
        if (rc == 0)
            break;
        {
            cmi_event_t ev;

            if (b->rx.type == CMI_H4_ACL) {
                if (b->acl_cb != NULL &&
                    b->acl_cb(b->acl_arg, b->rx.pkt, b->rx.pkt_len) < 0) {
                    b->state = BLE_HCI_ERROR;
                    return -1;
                }
                continue;
            }
            if (cmi_event_parse(b->rx.pkt, b->rx.pkt_len, &ev) != 0 ||
                handle_event(b, &ev) != 0) {
                b->state = BLE_HCI_ERROR;
                return -1;
            }
        }
        if (settled(b))
            return 1;
    }

    if (b->state == BLE_HCI_ERROR)
        return -1;
    return settled(b) ? 1 : 0;
}

int ble_hci_ready(const ble_hci_t *b)
{
    return b != NULL && b->state == BLE_HCI_READY;
}

int ble_hci_advertising(const ble_hci_t *b)
{
    return b != NULL && b->state == BLE_HCI_ADVERTISING;
}

int ble_hci_scanning(const ble_hci_t *b)
{
    return b != NULL && b->state == BLE_HCI_SCANNING;
}

int ble_hci_connected(const ble_hci_t *b)
{
    return b != NULL && b->state == BLE_HCI_CONNECTED;
}

int ble_hci_active(const ble_hci_t *b)
{
    return b != NULL &&
           (b->state == BLE_HCI_ADVERTISING || b->state == BLE_HCI_CONNECTED);
}

int ble_hci_ext_supported(const ble_hci_t *b)
{
    if (b == NULL || !b->caps_valid)
        return 0;
    /* LE feature bit 12 lives in byte 1, bit 4. */
    return (b->le_features[1] & BLE_HCI_FEAT_EXT_ADV) != 0 ? 1 : 0;
}
