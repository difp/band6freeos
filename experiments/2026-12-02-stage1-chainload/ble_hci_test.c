/*
 * Host test for the MIT BLE bring-up state machine and the CMAC->host H:4
 * reassembler.  A simulated CMAC peer consumes vendor command frames from
 * the C2S ring and writes H:4 events into the S2C ring, including a packet
 * that wraps at the end of the 504-byte ring.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_hci.h"
#include "cmac_cmi.h"

#include <stdio.h>
#include <string.h>

static int failures;
static int checks;

/* Last vendor command the simulated peer consumed. */
static uint8_t last_cmd_params[BLE_HCI_MAX_PARAMS];
static uint16_t last_cmd_plen;
static uint16_t last_cmd_opcode;

/* Controller capabilities the simulated peer reports.  Byte 1 bit 4 is LE
 * Extended Advertising, bit 5 is LE Periodic Advertising. */
static uint8_t peer_features[8];
static uint16_t peer_acl_mtu;
static uint8_t peer_max_pkt;
static uint8_t peer_num_pkts;
static int peer_reject_next;

static void check(const char *what, int ok)
{
    checks++;
    printf("  %s: %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok)
        failures++;
}

static const uint8_t reset_cc[] = {
    0x04, 0x0E, 0x04, 0x01, 0x03, 0x0C, 0x00
};
static const uint8_t version_cc[] = {
    0x04, 0x0E, 0x0C, 0x01, 0x01, 0x10,
    0x00, 0x09, 0x00, 0x00, 0x09, 0x00, 0x00, 0x00, 0x00
};
static const uint8_t addr_cc[] = {
    0x04, 0x0E, 0x0A, 0x01, 0x05, 0x14,
    0x00, 0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF
};

static void peer_init(cmi_mbox_t *m)
{
    memset(m, 0, sizeof(*m));
    m->magic = CMI_MBOX_MAGIC;
    m->flags = 0;
    m->wr = 0;
    m->rd = 0;
}

static void peer_clear_resync(cmi_mbox_t *m)
{
    m->flags &= (uint16_t)~CMI_FLAG_RESYNC;
}

/* A running peer owns this block: magic and an empty ring, no resync. */
static void peer_ring_init(cmi_mbox_t *m)
{
    cmi_ring_init(m);
    peer_clear_resync(m);
}

static int mbox_read(cmi_mbox_t *m, uint8_t *dst, uint16_t len)
{
    uint16_t rd = m->rd;
    uint16_t i;

    for (i = 0; i < len; i++) {
        if (rd == m->wr)
            return -1;
        dst[i] = m->data[rd];
        rd = (uint16_t)((rd + 1u) % CMI_MBOX_DATA);
    }
    m->rd = rd;
    return 0;
}

static int mbox_write(cmi_mbox_t *m, const uint8_t *src, uint16_t len)
{
    uint16_t wr = m->wr;
    uint16_t i;

    for (i = 0; i < len; i++) {
        m->data[wr] = src[i];
        wr = (uint16_t)((wr + 1u) % CMI_MBOX_DATA);
    }
    m->wr = wr;
    return 0;
}

static int peer_expect_cmd(cmi_mbox_t *m, uint16_t opcode,
                           const uint8_t *params, uint16_t plen)
{
    uint8_t hdr[CMI_FRAME_HDR];
    uint8_t buf[32];
    uint16_t len;

    if (mbox_read(m, hdr, sizeof(hdr)) != 0)
        return -1;
    if (hdr[0] != CMI_TYPE_MSG || hdr[1] != 0x05 || hdr[2] != 0x08 ||
        hdr[3] != 0x00 || hdr[4] != 0x00)
        return -1;
    if ((uint16_t)(hdr[5] | (hdr[6] << 8)) != opcode)
        return -1;
    len = (uint16_t)(hdr[7] | (hdr[8] << 8));
    if (len != plen || len > sizeof(buf))
        return -1;
    if (len > 0 && mbox_read(m, buf, len) != 0)
        return -1;
    if (len > 0 && memcmp(buf, params, len) != 0)
        return -1;
    return 0;
}

static void peer_send(cmi_mbox_t *m, const uint8_t *pkt, uint16_t len)
{
    mbox_write(m, pkt, len);
}

static uint16_t ring_avail(const cmi_mbox_t *m)
{
    uint16_t wr = m->wr;
    uint16_t rd = m->rd;

    if (wr >= rd)
        return (uint16_t)(wr - rd);
    return (uint16_t)(CMI_MBOX_DATA - rd + wr);
}

/* Copy without consuming: the peer only takes a command once the whole
 * vendor frame is present, like the real byte ring consumer. */
static int peer_take_cmd(cmi_mbox_t *m, uint8_t *buf, uint16_t cap,
                         uint16_t *total)
{
    uint16_t avail = ring_avail(m);
    uint16_t rd = m->rd;
    uint16_t len;
    uint16_t i;

    if (avail < CMI_FRAME_HDR)
        return 0;
    for (i = 0; i < CMI_FRAME_HDR; i++)
        buf[i] = m->data[(uint16_t)((rd + i) % CMI_MBOX_DATA)];
    len = (uint16_t)(buf[7] | (buf[8] << 8));
    *total = (uint16_t)(CMI_FRAME_HDR + len);
    if (*total > cap || avail < *total)
        return 0;
    for (i = CMI_FRAME_HDR; i < *total; i++)
        buf[i] = m->data[(uint16_t)((rd + i) % CMI_MBOX_DATA)];
    m->rd = (uint16_t)((rd + *total) % CMI_MBOX_DATA);
    return 1;
}

/* The peer's consumer: clear the resync flag on its input block, then take
 * one vendor command and write the matching H:4 event.  Returns the opcode
 * it answered, 0 when there was nothing to do, -1 on a malformed frame. */
static int peer_service(cmi_mbox_t *out, cmi_mbox_t *in)
{
    uint8_t buf[CMI_FRAME_HDR + BLE_HCI_MAX_PARAMS];
    uint16_t total = 0;
    uint16_t opcode;

    if (out->flags & CMI_FLAG_RESYNC)
        out->flags &= (uint16_t)~CMI_FLAG_RESYNC;
    if (!peer_take_cmd(out, buf, sizeof(buf), &total))
        return 0;
    if (total < CMI_FRAME_HDR || buf[0] != CMI_TYPE_MSG ||
        buf[1] != 0x05 || buf[2] != 0x08)
        return -1;
    opcode = (uint16_t)(buf[5] | (buf[6] << 8));
    last_cmd_opcode = opcode;
    last_cmd_plen = (uint16_t)(total - CMI_FRAME_HDR);
    memcpy(last_cmd_params, buf + CMI_FRAME_HDR, last_cmd_plen);

    if (peer_reject_next) {
        uint8_t cc[7] = {
            0x04, 0x0E, 0x04, 0x01,
            (uint8_t)(opcode & 0xFF), (uint8_t)(opcode >> 8), 0x01
        };
        peer_reject_next = 0;
        peer_send(in, cc, sizeof(cc));
        return (int)opcode;
    }

    switch (opcode) {
    case BLE_HCI_OP_RESET:
        peer_send(in, reset_cc, sizeof(reset_cc));
        break;
    case BLE_HCI_OP_READ_VERSION:
        peer_send(in, version_cc, sizeof(version_cc));
        break;
    case BLE_HCI_OP_READ_BD_ADDR:
        peer_send(in, addr_cc, sizeof(addr_cc));
        break;
    case BLE_HCI_OP_LE_READ_FEATURES: {
        uint8_t cc[15] = {
            0x04, 0x0E, 0x0C, 0x01,
            (uint8_t)(opcode & 0xFF), (uint8_t)(opcode >> 8), 0x00,
            peer_features[0], peer_features[1], peer_features[2],
            peer_features[3], peer_features[4], peer_features[5],
            peer_features[6], peer_features[7]
        };
        peer_send(in, cc, sizeof(cc));
        break;
    }
    case BLE_HCI_OP_LE_READ_BUFFER: {
        uint8_t cc[11] = {
            0x04, 0x0E, 0x08, 0x01,
            (uint8_t)(opcode & 0xFF), (uint8_t)(opcode >> 8), 0x00,
            (uint8_t)(peer_acl_mtu & 0xFF), (uint8_t)(peer_acl_mtu >> 8),
            peer_max_pkt, peer_num_pkts
        };
        peer_send(in, cc, sizeof(cc));
        break;
    }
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
    case BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE: {
        uint8_t cc[7] = {
            0x04, 0x0E, 0x04, 0x01,
            (uint8_t)(opcode & 0xFF), (uint8_t)(opcode >> 8), 0x00
        };
        peer_send(in, cc, sizeof(cc));
        break;
    }
    default:
        return -1;
    }
    return (int)opcode;
}

/* Poll and let the peer answer until `target` is reached. */
static int run_peer(ble_hci_t *b, cmi_mbox_t *out, cmi_mbox_t *in,
                    enum ble_hci_state target)
{
    for (int i = 0; i < 128; i++) {
        if (b->state == target)
            return 1;
        if (ble_hci_poll(b) < 0)
            return -1;
        if (b->state == target)
            return 1;
        if (peer_service(out, in) < 0)
            return -1;
    }
    return 0;
}


/* Fresh rings, bring-up to READY. */
static int peer_bringup(ble_hci_t *b, cmi_mbox_t *out, cmi_mbox_t *in)
{
    peer_ring_init(out);
    peer_ring_init(in);
    if (ble_hci_init(b, out, in) != 0 || ble_hci_start(b) != 0)
        return -1;
    return run_peer(b, out, in, BLE_HCI_READY);
}

/* Features + buffer read, leaving the controller in READY. */
static int peer_probe(ble_hci_t *b, cmi_mbox_t *out, cmi_mbox_t *in)
{
    if (ble_hci_probe_caps(b) != 0)
        return -1;
    if (peer_service(out, in) < 0 || ble_hci_poll(b) < 0)
        return -1;
    if (peer_service(out, in) < 0 || ble_hci_poll(b) < 0)
        return -1;
    return ble_hci_ready(b) ? 1 : 0;
}

static uint8_t acl_seen[64];
static uint16_t acl_seen_len;
static int acl_mode;              /* 0 copy, 1 fail */
static int acl_calls;

static int acl_capture(void *arg, const uint8_t *pkt, uint16_t len)
{
    (void)arg;
    acl_calls++;
    if (acl_mode == 1)
        return -1;
    if (len > sizeof(acl_seen))
        return -1;
    memcpy(acl_seen, pkt, len);
    acl_seen_len = len;
    return 0;
}

int main(void)
{
    cmi_mbox_t host_out, host_in;
    ble_hci_t ble;
    uint8_t frame[CMI_FRAME_HDR + 8];
    size_t n;

    printf("BLE HCI bring-up test\n");

    printf("\n1. command encoding\n");
    n = cmi_pack_cmd(BLE_HCI_OP_RESET, 0, NULL, 0, frame, sizeof(frame));
    check("Reset frame is 9 bytes", n == 9);
    check("Reset frame bytes",
          n == 9 && memcmp(frame, "\x05\x05\x08\x00\x00\x03\x0c\x00\x00",
                           9) == 0);
    {
        static const uint8_t addr[6] = { 1, 2, 3, 4, 5, 6 };
        n = cmi_pack_cmd(0x2005, 2, addr, 6, frame, sizeof(frame));
        check("command with parameters is 15 bytes", n == 15);
        check("opcode and connection index",
              n == 15 && frame[3] == 2 && frame[5] == 0x05 &&
              frame[6] == 0x20 && frame[7] == 6);
    }

    printf("\n2. resync keeps the first command deferred\n");
    peer_init(&host_out);
    peer_init(&host_in);
    peer_clear_resync(&host_in);
    check("init ok", ble_hci_init(&ble, &host_out, &host_in) == 0);
    check("start ok", ble_hci_start(&ble) == 0);
    check("command deferred while peer has not resynced",
          host_out.wr == 0 && (host_out.flags & CMI_FLAG_TX_PENDING));
    check("poll made no progress", ble_hci_poll(&ble) == 0);
    check("still deferred", host_out.wr == 0);
    peer_clear_resync(&host_out);
    check("poll after resync", ble_hci_poll(&ble) == 0);
    check("Reset sent", peer_expect_cmd(&host_out, BLE_HCI_OP_RESET,
                                        NULL, 0) == 0);

    printf("\n3. Reset -> Read Version -> Read BD_ADDR\n");
    peer_send(&host_in, reset_cc, sizeof(reset_cc));
    check("Reset complete accepted", ble_hci_poll(&ble) == 0);
    check("state waits for version", ble.state == BLE_HCI_WAIT_VERSION);
    check("Read Local Version sent",
          peer_expect_cmd(&host_out, BLE_HCI_OP_READ_VERSION, NULL, 0) == 0);
    peer_send(&host_in, version_cc, sizeof(version_cc));
    check("version complete accepted", ble_hci_poll(&ble) == 0);
    check("state waits for address", ble.state == BLE_HCI_WAIT_ADDR);
    check("Read BD_ADDR sent",
          peer_expect_cmd(&host_out, BLE_HCI_OP_READ_BD_ADDR, NULL, 0) == 0);
    peer_send(&host_in, addr_cc, sizeof(addr_cc));
    check("address complete makes transport ready", ble_hci_poll(&ble) == 1);
    check("ready predicate", ble_hci_ready(&ble));
    check("HCI version kept", ble.version[0] == 0x09);
    check("LMP version kept", ble.version[3] == 0x09);
    check("BD_ADDR kept",
          memcmp(ble.bd_addr, "\xa3\xa5\xa3\x93\xf2\xff", 6) == 0);

    printf("\n4. event split across the ring wrap\n");
    peer_init(&host_out);
    peer_init(&host_in);
    check("init ok", ble_hci_init(&ble, &host_out, &host_in) == 0);
    peer_clear_resync(&host_out);
    host_in.wr = CMI_MBOX_DATA - 4;
    host_in.rd = host_in.wr;
    check("start ok", ble_hci_start(&ble) == 0);
    check("first poll sends Reset", ble_hci_poll(&ble) == 0);
    check("Reset sent", peer_expect_cmd(&host_out, BLE_HCI_OP_RESET,
                                        NULL, 0) == 0);
    peer_send(&host_in, reset_cc, sizeof(reset_cc));   /* wraps */
    check("wrapped event parsed", ble_hci_poll(&ble) == 0);
    check("state advanced after wrap", ble.state == BLE_HCI_WAIT_VERSION);
    check("Read Version sent",
          peer_expect_cmd(&host_out, BLE_HCI_OP_READ_VERSION, NULL, 0) == 0);

    printf("\n5. Command Status 0x0f does not advance the state\n");
    {
        static const uint8_t status_ok[] = {
            0x04, 0x0F, 0x04, 0x00, 0x01, 0x01, 0x10
        };
        peer_send(&host_in, status_ok, sizeof(status_ok));
        check("status event ignored", ble_hci_poll(&ble) == 0);
        check("still waiting for version", ble.state == BLE_HCI_WAIT_VERSION);
        check("no extra command", host_out.wr == host_out.rd);
    }

    printf("\n6. error status fails the bring-up\n");
    {
        static const uint8_t version_err[] = {
            0x04, 0x0E, 0x04, 0x01, 0x01, 0x10, 0x01
        };
        peer_send(&host_in, version_err, sizeof(version_err));
        check("error returned", ble_hci_poll(&ble) == -1);
        check("state is ERROR", ble.state == BLE_HCI_ERROR);
        check("status recorded", ble.last_status == 1);
        check("no further command", host_out.wr == host_out.rd);
    }

    printf("\n7. unexpected opcode is ignored\n");
    peer_init(&host_out);
    peer_init(&host_in);
    check("init ok", ble_hci_init(&ble, &host_out, &host_in) == 0);
    peer_clear_resync(&host_out);
    check("start ok", ble_hci_start(&ble) == 0);
    check("poll sends Reset", ble_hci_poll(&ble) == 0);
    check("Reset sent", peer_expect_cmd(&host_out, BLE_HCI_OP_RESET,
                                        NULL, 0) == 0);
    {
        static const uint8_t other_cc[] = {
            0x04, 0x0E, 0x04, 0x01, 0x03, 0x0C, 0x00
        };
        static const uint8_t wrong_opcode[] = {
            0x04, 0x0E, 0x04, 0x01, 0x01, 0x18, 0x00
        };
        peer_send(&host_in, wrong_opcode, sizeof(wrong_opcode));
        check("stale response ignored", ble_hci_poll(&ble) == 0);
        check("still waiting for Reset", ble.state == BLE_HCI_WAIT_RESET);
        peer_send(&host_in, other_cc, sizeof(other_cc));
        check("real response accepted", ble_hci_poll(&ble) == 0);
        check("moved to version", ble.state == BLE_HCI_WAIT_VERSION);
    }

    printf("\n8. malformed stream and parser inputs\n");
    {
        cmi_stream_t st;
        cmi_event_t ev;
        const uint8_t bad_type[] = { 0x09, 0x00 };
        const uint8_t short_evt[] = { 0x04, 0x0E, 0x04, 0x01 };
        static const uint8_t status_pkt[] = {
            0x04, 0x0F, 0x04, 0x00, 0x01, 0x03, 0x0C
        };
        cmi_event_t status_ev;
        cmi_cmd_complete_t cc;

        cmi_stream_init(&st);
        check("unknown H:4 type rejected",
              cmi_stream_feed(&st, bad_type[0]) == -1);
        check("event parser rejects short packet",
              cmi_event_parse(short_evt, sizeof(short_evt), &ev) == -1);
        check("event parser accepts a valid packet",
              cmi_event_parse(reset_cc, sizeof(reset_cc), &ev) == 0 &&
              ev.code == 0x0E && ev.plen == 4);
        check("status event parses as an event",
              cmi_event_parse(status_pkt, sizeof(status_pkt), &status_ev) == 0);
        check("command-complete parser rejects a status event",
              cmi_cmd_complete_parse(&status_ev, &cc) == -1);
    }

    printf("\n9. ring byte stream feeds one packet at a time\n");
    {
        cmi_stream_t st;
        uint16_t i;
        int done = 0;

        cmi_stream_init(&st);
        for (i = 0; i < sizeof(addr_cc); i++) {
            int rc = cmi_stream_feed(&st, addr_cc[i]);
            if (rc == 1) {
                done = 1;
                break;
            }
            if (rc != 0)
                break;
        }
        check("completed exactly at the last byte",
              done && i == sizeof(addr_cc) - 1);
        check("packet length matches", st.pkt_len == sizeof(addr_cc));
        check("packet type is event", st.pkt[0] == CMI_H4_EVT);
    }

    printf("\n10. ACL data is passed through, not decoded as an event\n");
    {
        static const uint8_t acl[] = {
            0x02, 0x01, 0x00, 0x04, 0x00, 0xAA, 0xBB, 0xCC, 0xDD
        };
        cmi_stream_t st;
        cmi_event_t ev;
        uint16_t i;
        int done = 0;

        cmi_stream_init(&st);
        for (i = 0; i < sizeof(acl); i++) {
            if (cmi_stream_feed(&st, acl[i]) == 1) {
                done = 1;
                break;
            }
        }
        check("ACL completed", done && st.pkt_len == sizeof(acl));
        check("ACL type kept", st.pkt[0] == CMI_H4_ACL);
        check("ACL is not an event",
              cmi_event_parse(st.pkt, st.pkt_len, &ev) == -1);
    }

    printf("\n11. poll limit turns a silent controller into an error\n");
    peer_init(&host_out);
    peer_init(&host_in);
    check("init ok", ble_hci_init(&ble, &host_out, &host_in) == 0);
    peer_clear_resync(&host_out);
    ble.max_polls = 3;
    check("start ok", ble_hci_start(&ble) == 0);
    check("poll 1", ble_hci_poll(&ble) == 0);
    check("poll 2", ble_hci_poll(&ble) == 0);
    check("poll 3", ble_hci_poll(&ble) == 0);
    check("poll 4 times out", ble_hci_poll(&ble) == -1);
    check("timeout is an error state", ble.state == BLE_HCI_ERROR);

    printf("\n12. dynamic peer answers only after reading each command\n");
    {
        cmi_mbox_t out_ring, in_ring;
        int op;

        cmi_ring_init(&out_ring);
        peer_ring_init(&in_ring);
        check("peer startup clears the host ring resync",
              peer_service(&out_ring, &in_ring) == 0 &&
              !(out_ring.flags & CMI_FLAG_RESYNC));
        check("attach to pre-initialised rings",
              ble_hci_attach(&ble, &out_ring, &in_ring) == 0);
        check("start queues Reset", ble_hci_start(&ble) == 0);
        check("exactly one command is queued", ring_avail(&out_ring) == 9);
        check("peer has not answered yet", ring_avail(&in_ring) == 0);
        op = peer_service(&out_ring, &in_ring);
        check("peer read Reset", op == BLE_HCI_OP_RESET);
        check("peer consumed the command", ring_avail(&out_ring) == 0);
        check("one event is pending",
              ring_avail(&in_ring) == sizeof(reset_cc));
        check("no response processed before poll",
              ble.state == BLE_HCI_WAIT_RESET);
        check("poll advances to version",
              ble_hci_poll(&ble) == 0 && ble.state == BLE_HCI_WAIT_VERSION);
        check("Version is now queued", ring_avail(&out_ring) == 9);
        op = peer_service(&out_ring, &in_ring);
        check("peer read Read Local Version", op == BLE_HCI_OP_READ_VERSION);
        check("poll accepts version",
              ble_hci_poll(&ble) == 0 && ble.state == BLE_HCI_WAIT_ADDR);
        check("Read BD_ADDR queued", ring_avail(&out_ring) == 9);
        op = peer_service(&out_ring, &in_ring);
        check("peer read Read BD_ADDR", op == BLE_HCI_OP_READ_BD_ADDR);
        check("poll reaches READY",
              ble_hci_poll(&ble) == 1 && ble_hci_ready(&ble));
        check("no command left", ring_avail(&out_ring) == 0);
        check("address received", memcmp(ble.bd_addr,
              "\xa3\xa5\xa3\x93\xf2\xff", 6) == 0);
    }

    printf("\n13. dynamic peer event wraps at the ring end\n");
    {
        cmi_mbox_t out_ring;
        cmi_mbox_t in_ring;
        int op;

        cmi_ring_init(&out_ring);
        peer_ring_init(&in_ring);
        in_ring.wr = CMI_MBOX_DATA - 4;
        in_ring.rd = in_ring.wr;
        (void)peer_service(&out_ring, &in_ring);
        check("attach", ble_hci_attach(&ble, &out_ring, &in_ring) == 0);
        check("start", ble_hci_start(&ble) == 0);
        op = peer_service(&out_ring, &in_ring);
        check("peer answers Reset", op == BLE_HCI_OP_RESET);
        check("Reset event wrapped", in_ring.wr < in_ring.rd);
        check("wrapped Reset parsed",
              ble_hci_poll(&ble) == 0 && ble.state == BLE_HCI_WAIT_VERSION);
        op = peer_service(&out_ring, &in_ring);
        check("peer answers Version", op == BLE_HCI_OP_READ_VERSION);
        check("version parsed",
              ble_hci_poll(&ble) == 0 && ble.state == BLE_HCI_WAIT_ADDR);
        op = peer_service(&out_ring, &in_ring);
        check("peer answers BD_ADDR", op == BLE_HCI_OP_READ_BD_ADDR);
        check("wrapped path reaches READY",
              ble_hci_poll(&ble) == 1 && ble_hci_ready(&ble));
    }

    printf("\n14. advertising bring-up with a dynamic peer\n");
    {
        static const uint8_t adv[] = {
            0x02, 0x01, 0x06, 0x03, 0x09, 'O', 'S', 'S'
        };
        cmi_mbox_t out_ring;
        cmi_mbox_t in_ring;
        int op;

        cmi_ring_init(&out_ring);
        peer_ring_init(&in_ring);
        (void)peer_service(&out_ring, &in_ring);
        check("attach", ble_hci_attach(&ble, &out_ring, &in_ring) == 0);
        check("start", ble_hci_start(&ble) == 0);
        check("bring-up reaches READY",
              run_peer(&ble, &out_ring, &in_ring, BLE_HCI_READY) == 1);
        check("advertise accepted",
              ble_hci_advertise(&ble, adv, sizeof(adv), NULL, 0) == 0);
        check("waits for the event mask",
              ble.state == BLE_HCI_WAIT_EVENT_MASK);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Event Mask",
              op == BLE_HCI_OP_LE_SET_EVENT_MASK);
        check("event mask is 0x1f", last_cmd_plen == 8 &&
              last_cmd_params[0] == 0x1F);
        check("event mask tail is zero",
              last_cmd_params[1] == 0 && last_cmd_params[5] == 0);
        check("poll queues random address",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_RANDOM_ADDR);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Random Address",
              op == BLE_HCI_OP_LE_SET_RANDOM_ADDR);
        check("random address is the BD_ADDR", last_cmd_plen == 6 &&
              memcmp(last_cmd_params, "\xa3\xa5\xa3\x93\xf2\xff", 6) == 0);
        check("poll queues advertising parameters",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_ADV_PARAMS);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Advertising Parameters",
              op == BLE_HCI_OP_LE_SET_ADV_PARAMS);
        check("advertising parameters are 16 bytes", last_cmd_plen == 16);
        check("100 ms interval",
              last_cmd_params[0] == 0xA0 && last_cmd_params[2] == 0xA0 &&
              last_cmd_params[1] == 0 && last_cmd_params[3] == 0);
        check("ADV_IND on a random address",
              last_cmd_params[4] == 0x00 && last_cmd_params[5] == 0x01);
        check("all channels, open filter",
              last_cmd_params[13] == 0x07 && last_cmd_params[14] == 0x00);
        check("reserved byte is zero", last_cmd_params[15] == 0x00);
        check("poll queues advertising data",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_ADV_DATA);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Advertising Data",
              op == BLE_HCI_OP_LE_SET_ADV_DATA);
        check("advertising data length", last_cmd_plen == 32 &&
              last_cmd_params[0] == sizeof(adv));
        check("advertising data bytes", memcmp(last_cmd_params + 1, adv,
              sizeof(adv)) == 0);
        check("advertising data is padded", last_cmd_params[1 + sizeof(adv)] == 0);
        check("poll queues scan response",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_SCAN_RSP);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Scan Response Data",
              op == BLE_HCI_OP_LE_SET_SCAN_RSP);
        check("empty scan response", last_cmd_plen == 32 &&
              last_cmd_params[0] == 0 && last_cmd_params[1] == 0);
        check("poll queues advertising enable",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_ADV_ENABLE);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Advertising Enable",
              op == BLE_HCI_OP_LE_SET_ADV_ENABLE);
        check("advertising enabled", last_cmd_plen == 1 &&
              last_cmd_params[0] == 0x01);
        check("poll reaches ADVERTISING",
              ble_hci_poll(&ble) == 1 && ble_hci_advertising(&ble));
        check("active predicate", ble_hci_active(&ble));
        check("not ready any more", !ble_hci_ready(&ble));

        printf("\n15. LE Meta events while advertising\n");
        {
            static const uint8_t report[] = {
                0x04, 0x3E, 0x0F,
                0x02,                   /* LE Advertising Report */
                0x01,                   /* one report */
                0x00,                   /* ADV_IND */
                0x01,                   /* random address */
                0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF,
                0x03, 0xAA, 0xBB, 0xCC, /* data */
                0xC0                    /* RSSI -64 */
            };
            static const uint8_t conn[] = {
                0x04, 0x3E, 0x13,
                0x01,                   /* LE Connection Complete */
                0x00,                   /* status */
                0x01, 0x00,             /* handle 1 */
                0x01,                   /* peripheral role */
                0x00,                   /* public peer address */
                0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF,
                0x18, 0x00,             /* interval 24 */
                0x00, 0x00,             /* latency 0 */
                0x48, 0x00,             /* timeout 72 */
                0x00                    /* clock accuracy */
            };

            peer_send(&in_ring, report, sizeof(report));
            check("report poll", ble_hci_poll(&ble) == 1);
            check("one report counted", ble.adv_reports == 1);
            check("report type kept", ble.last_adv_type == 0x00);
            check("report address type kept", ble.last_adv_addr_type == 0x01);
            check("report address kept", memcmp(ble.last_adv_addr,
                  "\xa3\xa5\xa3\x93\xf2\xff", 6) == 0);
            check("report data kept", ble.last_adv_data_len == 3 &&
                  memcmp(ble.last_adv_data, "\xaa\xbb\xcc", 3) == 0);
            check("report RSSI kept", ble.last_adv_rssi == -64);
            check("still advertising", ble_hci_advertising(&ble));

            peer_send(&in_ring, conn, sizeof(conn));
            check("connection poll", ble_hci_poll(&ble) == 1);
            check("state is CONNECTED", ble_hci_connected(&ble));
            check("no longer advertising", !ble_hci_advertising(&ble));
            check("connection handle", ble.conn_handle == 1);
            check("connection role", ble.conn_role == 1);
            check("peer address type", ble.conn_peer_addr_type == 0);
            check("peer address", memcmp(ble.conn_peer_addr,
                  "\xa3\xa5\xa3\x93\xf2\xff", 6) == 0);
            check("connection interval", ble.conn_interval == 0x18);
            check("connection latency", ble.conn_latency == 0);
            check("supervision timeout", ble.conn_timeout == 0x48);
            check("clock accuracy", ble.conn_clock_accuracy == 0);
            check("active while connected", ble_hci_active(&ble));
            ble.max_polls = ble.polls + 1;
            check("idle poll keeps the connection",
                  ble_hci_poll(&ble) == 1 && ble_hci_connected(&ble));
            check("boot timeout budget does not expire later",
                  ble_hci_poll(&ble) == 1 && ble_hci_connected(&ble));
        }
    }

    printf("\n16. malformed LE Meta input is rejected\n");
    {
        cmi_event_t ev;
        cmi_le_meta_t meta;
        cmi_le_conn_complete_t cc;
        cmi_le_adv_report_t rep;
        static const uint8_t empty_meta[] = { 0x04, 0x3E, 0x00 };
        static const uint8_t short_conn[] = {
            0x04, 0x3E, 0x12, 0x01, 0x00, 0x01, 0x00,
            0x01, 0x00, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF,
            0x18, 0x00, 0x00, 0x00, 0x48, 0x00
        };
        static const uint8_t bad_report[] = {
            0x04, 0x3E, 0x0B, 0x02, 0x01, 0x00, 0x01,
            0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF, 0x1F
        };

        check("LE Meta needs a subevent",
              cmi_event_parse(empty_meta, sizeof(empty_meta), &ev) == 0 &&
              cmi_le_meta_parse(&ev, &meta) == -1);
        check("short connection event rejected",
              cmi_event_parse(short_conn, sizeof(short_conn), &ev) == 0 &&
              cmi_le_meta_parse(&ev, &meta) == 0 &&
              cmi_le_conn_complete_parse(&meta, &cc) == -1);
        check("report data overrun rejected",
              cmi_event_parse(bad_report, sizeof(bad_report), &ev) == 0 &&
              cmi_le_meta_parse(&ev, &meta) == 0 &&
              cmi_le_adv_report_parse(&meta, &rep) == -1);
        check("non-LE event is not LE Meta",
              cmi_event_parse(reset_cc, sizeof(reset_cc), &ev) == 0 &&
              cmi_le_meta_parse(&ev, &meta) == -1);
    }

    printf("\n17. LE capability probe\n");
    {
        cmi_mbox_t out_ring;
        cmi_mbox_t in_ring;
        int op;

        memset(peer_features, 0, sizeof(peer_features));
        peer_features[0] = 0x01;         /* LE Encryption */
        peer_features[1] = 0x30;         /* extended + periodic advertising */
        peer_acl_mtu = 251;
        peer_max_pkt = 10;
        peer_num_pkts = 8;
        peer_reject_next = 0;

        check("bring-up", peer_bringup(&ble, &out_ring, &in_ring) == 1);
        check("capabilities unknown yet",
              !ble.caps_valid && !ble_hci_ext_supported(&ble));
        check("probe accepted", ble_hci_probe_caps(&ble) == 0);
        check("waits for LE features",
              ble.state == BLE_HCI_WAIT_LE_FEATURES);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Read Local Supported Features", op == 0x2003);
        check("feature read has no parameters", last_cmd_plen == 0);
        check("poll queues the buffer read",
              ble_hci_poll(&ble) == 0 && ble.state == BLE_HCI_WAIT_LE_BUFFER);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Read Buffer Size", op == 0x2002);
        check("buffer read has no parameters", last_cmd_plen == 0);
        check("poll completes the probe",
              ble_hci_poll(&ble) == 1 && ble_hci_ready(&ble));
        check("caps valid", ble.caps_valid && ble.caps_status == 0);
        check("features kept", ble.le_features[1] == 0x30);
        check("extended advertising supported", ble_hci_ext_supported(&ble));
        check("LE ACL MTU kept", ble.le_acl_mtu == 251);
        check("LE packet budget kept",
              ble.le_max_pkt == 10 && ble.le_num_pkts == 8);

        /* A controller without feature bit 12 is not offered extended
         * procedures. */
        peer_features[1] = 0x20;         /* periodic only */
        check("reprobe accepted", ble_hci_probe_caps(&ble) == 0);
        check("reprobe features",
              peer_service(&out_ring, &in_ring) == 0x2003);
        check("reprobe polls", ble_hci_poll(&ble) == 0);
        check("reprobe buffer",
              peer_service(&out_ring, &in_ring) == 0x2002);
        check("reprobe done", ble_hci_poll(&ble) == 1);
        check("extended advertising unsupported",
              !ble_hci_ext_supported(&ble));
        check("extended scan refused",
              ble_hci_ext_scan(&ble, 0, 0) == -2);
        check("extended advertising refused",
              ble_hci_ext_advertise(&ble, NULL, 0, NULL, 0) == -2);
        check("refusal leaves the controller usable", ble_hci_ready(&ble));

        /* An unknown command is reported through caps_status, not by
         * killing the link. */
        peer_reject_next = 1;
        check("probe accepted again", ble_hci_probe_caps(&ble) == 0);
        check("peer rejects the feature read",
              peer_service(&out_ring, &in_ring) == 0x2003);
        check("rejected probe returns to READY",
              ble_hci_poll(&ble) == 1 && ble_hci_ready(&ble));
        check("capabilities marked invalid",
              !ble.caps_valid && ble.caps_status == 0x01);
    }

    printf("\n18. legacy scanning\n");
    {
        static const uint8_t report[] = {
            0x04, 0x3E, 0x0F,
            0x02,
            0x01,
            0x03,                   /* ADV_NONCONN_IND */
            0x00,                   /* public address */
            0x11, 0x22, 0x33, 0x44, 0x55, 0x66,
            0x03, 0x0D, 0x18, 0x0A, /* service data */
            0xB0                    /* RSSI -80 */
        };
        static const uint8_t scan_rsp[] = {
            0x04, 0x3E, 0x11,
            0x02,
            0x01,
            0x04,                   /* scan response */
            0x00,
            0x11, 0x22, 0x33, 0x44, 0x55, 0x66,
            0x05, 0x09, 'S', 'c', 'a', 'n',
            0xB0
        };
        cmi_mbox_t out_ring;
        cmi_mbox_t in_ring;
        int op;

        check("bring-up", peer_bringup(&ble, &out_ring, &in_ring) == 1);
        check("scan accepted", ble_hci_scan(&ble, 1, 1) == 0);
        check("waits for scan parameters",
              ble.state == BLE_HCI_WAIT_SCAN_PARAMS);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Scan Parameters",
              op == BLE_HCI_OP_LE_SET_SCAN_PARAMS);
        check("scan parameters are 7 bytes", last_cmd_plen == 7);
        check("active scan", last_cmd_params[0] == 0x01);
        check("100 ms interval",
              last_cmd_params[1] == 0xA0 && last_cmd_params[2] == 0x00);
        check("50 ms window",
              last_cmd_params[3] == 0x50 && last_cmd_params[4] == 0x00);
        check("public own address and open filter",
              last_cmd_params[5] == 0x00 && last_cmd_params[6] == 0x00);
        check("poll queues scan enable",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_SCAN_ENABLE);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Scan Enable",
              op == BLE_HCI_OP_LE_SET_SCAN_ENABLE);
        check("scan enabled with duplicate filtering",
              last_cmd_plen == 2 && last_cmd_params[0] == 0x01 &&
              last_cmd_params[1] == 0x01);
        check("poll reaches SCANNING",
              ble_hci_poll(&ble) == 1 && ble_hci_scanning(&ble));
        check("not advertising", !ble_hci_advertising(&ble));
        check("scanning is not the health state", !ble_hci_active(&ble));

        peer_send(&in_ring, report, sizeof(report));
        check("advertising report poll", ble_hci_poll(&ble) == 1);
        check("advertising report counted", ble.adv_reports == 1);
        check("legacy report is not extended", !ble.last_report_ext);
        check("advertising type kept", ble.last_adv_type == 0x03);
        check("advertising address kept", memcmp(ble.last_adv_addr,
              "\x11\x22\x33\x44\x55\x66", 6) == 0);
        check("advertising data kept", ble.last_adv_data_len == 3 &&
              memcmp(ble.last_adv_data, "\x0d\x18\x0a", 3) == 0);
        check("advertising RSSI kept", ble.last_adv_rssi == -80);
        check("no scan response yet", ble.scan_responses == 0);

        peer_send(&in_ring, scan_rsp, sizeof(scan_rsp));
        check("scan response poll", ble_hci_poll(&ble) == 1);
        check("scan response counted", ble.scan_responses == 1);
        check("two reports in total", ble.adv_reports == 2);
        check("scan response type kept", ble.last_adv_type == 0x04);
        check("scan response data kept", ble.last_adv_data_len == 5 &&
              memcmp(ble.last_adv_data, "\x09Scan", 5) == 0);
        check("still scanning", ble_hci_scanning(&ble));

        check("stop accepted", ble_hci_stop_scan(&ble) == 0);
        check("waits for scan disable",
              ble.state == BLE_HCI_WAIT_SCAN_DISABLE);
        op = peer_service(&out_ring, &in_ring);
        check("peer read scan disable",
              op == BLE_HCI_OP_LE_SET_SCAN_ENABLE);
        check("scan disabled", last_cmd_plen == 2 &&
              last_cmd_params[0] == 0x00 && last_cmd_params[1] == 0x00);
        check("poll returns to READY",
              ble_hci_poll(&ble) == 1 && ble_hci_ready(&ble));
    }

    printf("\n19. extended advertising\n");
    {
        uint8_t adv[40];
        uint8_t scan[2] = { 0x02, 0x01 };
        cmi_mbox_t out_ring;
        cmi_mbox_t in_ring;
        unsigned i;
        int op;

        for (i = 0; i < sizeof(adv); i++)
            adv[i] = (uint8_t)(0x40 + i);
        memset(peer_features, 0, sizeof(peer_features));
        peer_features[1] = 0x30;
        peer_reject_next = 0;

        check("bring-up", peer_bringup(&ble, &out_ring, &in_ring) == 1);
        check("probe", peer_probe(&ble, &out_ring, &in_ring) == 1);
        check("extended advertising supported", ble_hci_ext_supported(&ble));
        check("extended advertise accepted",
              ble_hci_ext_advertise(&ble, adv, sizeof(adv),
                                    scan, sizeof(scan)) == 0);
        check("waits for extended parameters",
              ble.state == BLE_HCI_WAIT_EXT_ADV_PARAMS);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Extended Advertising Parameters",
              op == BLE_HCI_OP_LE_SET_EXT_ADV_PARAMS);
        check("extended parameters are 25 bytes", last_cmd_plen == 25);
        check("handle zero", last_cmd_params[0] == 0x00);
        check("connectable extended PDU with TX power",
              last_cmd_params[1] == 0x41 && last_cmd_params[2] == 0x00);
        check("100 ms primary interval",
              last_cmd_params[3] == 0xA0 && last_cmd_params[4] == 0x00 &&
              last_cmd_params[5] == 0x00 && last_cmd_params[6] == 0xA0 &&
              last_cmd_params[7] == 0x00 && last_cmd_params[8] == 0x00);
        check("all channels, public own address",
              last_cmd_params[9] == 0x07 && last_cmd_params[10] == 0x00);
        check("public peer, open filter",
              last_cmd_params[11] == 0x00 && last_cmd_params[18] == 0x00);
        check("no TX power preference", last_cmd_params[19] == 0x7F);
        check("LE 1M on both PHYs",
              last_cmd_params[20] == 0x01 && last_cmd_params[22] == 0x01);
        check("secondary skip and SID zero",
              last_cmd_params[21] == 0x00 && last_cmd_params[23] == 0x00);
        check("scan notifications off", last_cmd_params[24] == 0x00);

        check("poll queues extended data",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_EXT_ADV_DATA);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Extended Advertising Data",
              op == BLE_HCI_OP_LE_SET_EXT_ADV_DATA);
        check("extended data length", last_cmd_plen == 4 + sizeof(adv));
        check("extended data header", last_cmd_params[0] == 0x00 &&
              last_cmd_params[1] == 0x03 && last_cmd_params[2] == 0x00 &&
              last_cmd_params[3] == sizeof(adv));
        check("extended data bytes",
              memcmp(last_cmd_params + 4, adv, sizeof(adv)) == 0);

        check("poll queues extended scan response",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_EXT_SCAN_RSP);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Extended Scan Response Data",
              op == BLE_HCI_OP_LE_SET_EXT_SCAN_RSP);
        check("scan response length", last_cmd_plen == 4 + sizeof(scan));
        check("scan response bytes",
              last_cmd_params[3] == sizeof(scan) &&
              memcmp(last_cmd_params + 4, scan, sizeof(scan)) == 0);

        check("poll queues extended enable",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_EXT_ADV_ENABLE);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Extended Advertising Enable",
              op == BLE_HCI_OP_LE_SET_EXT_ADV_ENABLE);
        check("one set, handle zero, no limit",
              last_cmd_plen == 6 && last_cmd_params[0] == 0x01 &&
              last_cmd_params[1] == 0x01 && last_cmd_params[2] == 0x00 &&
              last_cmd_params[3] == 0x00 && last_cmd_params[4] == 0x00 &&
              last_cmd_params[5] == 0x00);
        check("poll reaches ADVERTISING",
              ble_hci_poll(&ble) == 1 && ble_hci_advertising(&ble));
        check("extended advertising flag", ble.ext_adv == 1);
        check("health gate accepts extended advertising",
              ble_hci_active(&ble));

        {
            static const uint8_t ext_report[] = {
                0x04, 0x3E, 0x1D,
                0x0D,                   /* LE Extended Advertising Report */
                0x01,                   /* one report */
                0x13, 0x00,             /* connectable + scannable + legacy */
                0x01,                   /* random address */
                0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF,
                0x01,                   /* primary PHY LE 1M */
                0x01,                   /* secondary PHY LE 1M */
                0x00,                   /* SID */
                0x04,                   /* TX power 4 dBm */
                0xC0,                   /* RSSI -64 */
                0x00, 0x00,             /* no periodic advertising */
                0x00,                   /* direct address type */
                0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
                0x03, 0xAA, 0xBB, 0xCC
            };

            peer_send(&in_ring, ext_report, sizeof(ext_report));
            check("extended report poll", ble_hci_poll(&ble) == 1);
            check("extended report counted", ble.adv_reports == 1);
            check("extended report flag", ble.last_report_ext == 1);
            check("extended event type kept", ble.last_adv_events == 0x0013);
            check("extended address kept", memcmp(ble.last_adv_addr,
                  "\xa3\xa5\xa3\x93\xf2\xff", 6) == 0);
            check("extended PHY kept", ble.last_adv_phy == 0x01);
            check("extended SID kept", ble.last_adv_sid == 0x00);
            check("extended TX power kept", ble.last_adv_tx_power == 4);
            check("extended RSSI kept", ble.last_adv_rssi == -64);
            check("extended data kept", ble.last_adv_data_len == 3 &&
                  memcmp(ble.last_adv_data, "\xaa\xbb\xcc", 3) == 0);
            check("not a scan response", ble.scan_responses == 0);

            /* The event is accepted again and only advances the counter. */
            peer_send(&in_ring, ext_report, sizeof(ext_report));
            check("second extended report",
                  ble_hci_poll(&ble) == 1 && ble.adv_reports == 2);
            check("second report did not look like a scan response",
                  ble.scan_responses == 0);
        }

        printf("\n19b. extended advertising with a legacy PDU\n");
        {
            static const uint8_t small[] = {
                0x02, 0x01, 0x06, 0x03, 0x03, 0x0D, 0x18
            };
            static ble_hci_t ble2;
            cmi_mbox_t out2;
            cmi_mbox_t in2;
            int op2;

            memset(peer_features, 0, sizeof(peer_features));
            peer_features[1] = 0x30;
            peer_reject_next = 0;
            check("bring-up", peer_bringup(&ble2, &out2, &in2) == 1);
            check("probe", peer_probe(&ble2, &out2, &in2) == 1);
            check("accepted", ble_hci_ext_advertise(&ble2, small,
                  sizeof(small), NULL, 0) == 0);
            op2 = peer_service(&out2, &in2);
            check("25-byte parameters",
                  op2 == BLE_HCI_OP_LE_SET_EXT_ADV_PARAMS &&
                  last_cmd_plen == 25);
            check("legacy PDU stays connectable and scannable",
                  last_cmd_params[1] == 0x13 && last_cmd_params[2] == 0x00);
            check("public own address", last_cmd_params[10] == 0x00);
        }
    }

    printf("\n20. extended scanning and report iteration\n");
    {
        static const uint8_t ext_report[] = {
            0x04, 0x3E, 0x1D,
            0x0D,
            0x01,
            0x13, 0x00,
            0x01,
            0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF,
            0x01,
            0x01,
            0x00,
            0x04,
            0xC0,
            0x00, 0x00,
            0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x03, 0xAA, 0xBB, 0xCC
        };
        static const uint8_t ext_scan_rsp[] = {
            0x04, 0x3E, 0x1C,
            0x0D,
            0x01,
            0x08, 0x00,             /* scan response only */
            0x01,
            0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF,
            0x01,
            0x01,
            0x00,
            0x04,
            0xC0,
            0x00, 0x00,
            0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x02, 0x11, 0x22
        };
        cmi_mbox_t out_ring;
        cmi_mbox_t in_ring;
        int op;

        memset(peer_features, 0, sizeof(peer_features));
        peer_features[1] = 0x30;
        peer_reject_next = 0;

        check("bring-up", peer_bringup(&ble, &out_ring, &in_ring) == 1);
        check("probe", peer_probe(&ble, &out_ring, &in_ring) == 1);
        check("extended scan accepted", ble_hci_ext_scan(&ble, 0, 1) == 0);
        check("waits for extended scan parameters",
              ble.state == BLE_HCI_WAIT_EXT_SCAN_PARAMS);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Extended Scan Parameters",
              op == BLE_HCI_OP_LE_SET_EXT_SCAN_PARAMS);
        check("extended scan parameters are 8 bytes", last_cmd_plen == 8);
        check("public own address, open filter",
              last_cmd_params[0] == 0x00 && last_cmd_params[1] == 0x00);
        check("one PHY, passive scan",
              last_cmd_params[2] == 0x01 && last_cmd_params[3] == 0x00);
        check("100 ms interval, 50 ms window",
              last_cmd_params[4] == 0xA0 && last_cmd_params[5] == 0x00 &&
              last_cmd_params[6] == 0x50 && last_cmd_params[7] == 0x00);
        check("poll queues extended scan enable",
              ble_hci_poll(&ble) == 0 &&
              ble.state == BLE_HCI_WAIT_EXT_SCAN_ENABLE);
        op = peer_service(&out_ring, &in_ring);
        check("peer read LE Set Extended Scan Enable",
              op == BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE);
        check("extended scan enabled with filtering",
              last_cmd_plen == 6 && last_cmd_params[0] == 0x01 &&
              last_cmd_params[1] == 0x01 && last_cmd_params[2] == 0x00 &&
              last_cmd_params[3] == 0x00 && last_cmd_params[4] == 0x00 &&
              last_cmd_params[5] == 0x00);
        check("poll reaches SCANNING",
              ble_hci_poll(&ble) == 1 && ble_hci_scanning(&ble));
        check("extended scanning flag", ble.ext_scan == 1);

        peer_send(&in_ring, ext_report, sizeof(ext_report));
        check("extended report while scanning",
              ble_hci_poll(&ble) == 1 && ble.adv_reports == 1);
        check("extended report fields", ble.last_report_ext == 1 &&
              ble.last_adv_events == 0x0013 && ble.last_adv_phy == 0x01);

        peer_send(&in_ring, ext_scan_rsp, sizeof(ext_scan_rsp));
        check("extended scan response",
              ble_hci_poll(&ble) == 1 && ble.scan_responses == 1 &&
              (ble.last_adv_events & 0x0008) != 0);

        check("extended stop accepted", ble_hci_stop_scan(&ble) == 0);
        op = peer_service(&out_ring, &in_ring);
        check("peer read extended scan disable",
              op == BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE);
        check("extended scan disabled",
              last_cmd_plen == 6 && last_cmd_params[0] == 0x00);
        check("poll returns to READY",
              ble_hci_poll(&ble) == 1 && ble_hci_ready(&ble));

        /* Two reports in one event: the parser walks them by offset. */
        {
            uint8_t params[1 + 27 + 25];
            cmi_le_meta_t meta;
            cmi_le_ext_adv_report_t r1, r2;
            uint16_t o = 1;

            memset(params, 0, sizeof(params));
            params[0] = 2;
            params[o + 0] = 0x13; params[o + 1] = 0x00;
            params[o + 2] = 0x01;
            params[o + 9] = 0x01;
            params[o + 10] = 0x02;
            params[o + 11] = 0x07;
            params[o + 12] = 0x03;
            params[o + 13] = 0xB0;
            params[o + 23] = 0x03;
            params[o + 24] = 0xDE; params[o + 25] = 0xAD;
            params[o + 26] = 0xBE;
            o = (uint16_t)(o + 27);
            params[o + 0] = 0x08; params[o + 1] = 0x00;
            params[o + 2] = 0x00;
            params[o + 23] = 0x01;
            params[o + 24] = 0x77;

            meta.code = CMI_LE_EXT_ADV_REPORT;
            meta.params = params;
            meta.plen = sizeof(params);
            check("first of two reports",
                  cmi_le_ext_adv_report_parse(&meta, 0, &r1) == 0 &&
                  r1.data_len == 3 && r1.next_offset == 27);
            check("second report via offset",
                  cmi_le_ext_adv_report_parse(&meta, r1.next_offset, &r2) == 0 &&
                  r2.data_len == 1 && r2.data[0] == 0x77 &&
                  r2.next_offset == 0);
            meta.plen = 1 + 27;
            check("single report has no successor",
                  cmi_le_ext_adv_report_parse(&meta, 0, &r2) == 0 &&
                  r2.next_offset == 0);
            meta.plen = sizeof(params);
            check("offset past the event rejected",
                  cmi_le_ext_adv_report_parse(&meta, meta.plen, &r2) == -1);
        }
    }

    printf("\n21. ACL routing and disconnection\n");
    {
        static const uint8_t conn_cc[] = {
            0x04, 0x3E, 0x13, 0x01, 0x00, 0x40, 0x00, 0x00, 0x00,
            0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF,
            0x06, 0x00, 0x00, 0x00, 0xC8, 0x00, 0x00
        };
        static const uint8_t conn2_cc[] = {
            0x04, 0x3E, 0x13, 0x01, 0x00, 0x41, 0x00, 0x00, 0x00,
            0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF,
            0x06, 0x00, 0x00, 0x00, 0xC8, 0x00, 0x00
        };
        static const uint8_t disc[] = {
            0x04, 0x05, 0x04, 0x00, 0x40, 0x00, 0x13
        };
        static const uint8_t acl[] = {
            0x02, 0x40, 0x00, 0x06, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06
        };
        static const uint8_t acl2[] = {
            0x02, 0x41, 0x00, 0x02, 0x00, 0xAA, 0xBB
        };

        memset(acl_seen, 0, sizeof(acl_seen));
        acl_seen_len = 0;
        acl_calls = 0;
        acl_mode = 0;
        check("bring-up to READY", peer_bringup(&ble, &host_out, &host_in) == 1);
        check("advertising starts",
              ble_hci_advertise(&ble, (const uint8_t *)"\x02\x01\x06", 3,
                                NULL, 0) == 0 &&
              run_peer(&ble, &host_out, &host_in, BLE_HCI_ADVERTISING) == 1);

        peer_send(&host_in, conn_cc, sizeof(conn_cc));
        check("connection complete accepted", ble_hci_poll(&ble) == 1);
        check("link is connected", ble_hci_connected(&ble));
        check("connection handle kept", ble.conn_handle == 0x0040);
        check("connection interval kept", ble.conn_interval == 6);

        ble_hci_set_acl_handler(&ble, acl_capture, NULL);
        peer_send(&host_in, acl, sizeof(acl));
        check("ACL packet consumed by the handler",
              ble_hci_poll(&ble) == 1);
        check("callback called once", acl_calls == 1);
        check("callback saw the whole H:4 packet",
              acl_seen_len == sizeof(acl) &&
              memcmp(acl_seen, acl, sizeof(acl)) == 0);

        peer_send(&host_in, disc, sizeof(disc));
        check("disconnect accepted", ble_hci_poll(&ble) == 1);
        check("disconnect returns to READY", ble_hci_ready(&ble));
        check("disconnect counter", ble.disconnects == 1);
        check("disconnect reason kept", ble.last_disconn_reason == 0x13);
        check("connection handle cleared", ble.conn_handle == 0);

        check("advertising restarts after disconnect",
              ble_hci_advertise(&ble, (const uint8_t *)"\x02\x01\x06", 3,
                                NULL, 0) == 0 &&
              run_peer(&ble, &host_out, &host_in, BLE_HCI_ADVERTISING) == 1);
        peer_send(&host_in, conn2_cc, sizeof(conn2_cc));
        check("second connection accepted", ble_hci_poll(&ble) == 1 &&
              ble.conn_handle == 0x0041);

        ble_hci_set_acl_handler(&ble, NULL, NULL);
        acl_calls = 0;
        peer_send(&host_in, acl2, sizeof(acl2));
        check("ACL without a handler is ignored", ble_hci_poll(&ble) == 1);
        check("no callback with no handler", acl_calls == 0);
        check("link stays connected", ble_hci_connected(&ble));

        acl_mode = 1;
        ble_hci_set_acl_handler(&ble, acl_capture, NULL);
        peer_send(&host_in, acl2, sizeof(acl2));
        check("handler failure puts the link into ERROR",
              ble_hci_poll(&ble) == -1 && ble.state == BLE_HCI_ERROR);
    }

    printf("\n%d checks, %d failure(s)\n", checks, failures);
    return failures ? 1 : 0;
}
