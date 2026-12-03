/*
 * Minimal host-side BLE controller driver over the CMI ring.
 *
 * This is the first real user of the CMAC transport in the MIT OS: it sends
 * standard HCI commands in the stock host->CMAC vendor envelope and parses
 * the controller's CMAC->host H:4 event stream.  It brings the controller up
 * (Reset / Read Local Version / Read BD_ADDR), can probe its LE features and
 * buffer size, and then runs one of four procedures:
 *
 *   legacy advertising   event mask, random address, parameters, data,
 *                        scan response, enable
 *   legacy scanning      scan parameters, scan enable
 *   extended advertising 0x2036/0x2037/0x2038/0x2039
 *   extended scanning    0x2041/0x2042
 *
 * While advertising or scanning it decodes LE Meta events: legacy and
 * extended advertising reports are recorded, a successful connection
 * complete moves to CONNECTED.
 *
 * Extended commands are only attempted when the caller asks for them; the
 * controller's LE feature bit 12 (LE Extended Advertising) is available
 * through ble_hci_ext_supported() after ble_hci_probe_caps().
 *
 * Offline only: the module is tested against a simulated CMAC peer.  It has
 * not run on the band and does not touch flash.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef BLE_HCI_H
#define BLE_HCI_H

#include "cmac_cmi.h"

#include <stdint.h>

#define BLE_HCI_OP_RESET             0x0C03u
#define BLE_HCI_OP_READ_VERSION      0x1001u
#define BLE_HCI_OP_READ_BD_ADDR      0x1405u
#define BLE_HCI_OP_LE_READ_BUFFER    0x2002u
#define BLE_HCI_OP_LE_READ_FEATURES  0x2003u
#define BLE_HCI_OP_LE_SET_EVENT_MASK 0x2001u
#define BLE_HCI_OP_LE_SET_RANDOM_ADDR 0x2005u
#define BLE_HCI_OP_LE_SET_ADV_PARAMS 0x2006u
#define BLE_HCI_OP_LE_SET_ADV_DATA   0x2008u
#define BLE_HCI_OP_LE_SET_SCAN_RSP   0x2009u
#define BLE_HCI_OP_LE_SET_ADV_ENABLE 0x200Au
#define BLE_HCI_OP_LE_SET_SCAN_PARAMS 0x200Bu
#define BLE_HCI_OP_LE_SET_SCAN_ENABLE 0x200Cu
#define BLE_HCI_OP_LE_SET_EXT_ADV_PARAMS 0x2036u
#define BLE_HCI_OP_LE_SET_EXT_ADV_DATA   0x2037u
#define BLE_HCI_OP_LE_SET_EXT_SCAN_RSP   0x2038u
#define BLE_HCI_OP_LE_SET_EXT_ADV_ENABLE 0x2039u
#define BLE_HCI_OP_LE_SET_EXT_SCAN_PARAMS 0x2041u
#define BLE_HCI_OP_LE_SET_EXT_SCAN_ENABLE 0x2042u

/* Parameter blocks sent to the controller.  The legacy advertising data
 * commands always take 32 bytes (length + 31), Set Advertising Parameters
 * takes 16 bytes (the 15-byte Bluetooth structure plus the reserved byte the
 * stock host also sends).  Extended data commands add 4 header bytes to a
 * payload of up to 191 bytes, so the general limit is 208. */
#define BLE_HCI_MAX_PARAMS  208u
#define BLE_HCI_ADV_DATA     31u
#define BLE_HCI_EXT_ADV_DATA 191u

/* LE feature bit 12, byte 1 bit 4. */
#define BLE_HCI_FEAT_EXT_ADV 0x0010u

enum ble_hci_state {
    BLE_HCI_IDLE = 0,
    BLE_HCI_WAIT_RESET,
    BLE_HCI_WAIT_VERSION,
    BLE_HCI_WAIT_ADDR,
    BLE_HCI_READY,
    BLE_HCI_WAIT_EVENT_MASK,
    BLE_HCI_WAIT_RANDOM_ADDR,
    BLE_HCI_WAIT_ADV_PARAMS,
    BLE_HCI_WAIT_ADV_DATA,
    BLE_HCI_WAIT_SCAN_RSP,
    BLE_HCI_WAIT_ADV_ENABLE,
    BLE_HCI_ADVERTISING,
    BLE_HCI_CONNECTED,
    BLE_HCI_WAIT_LE_FEATURES,
    BLE_HCI_WAIT_LE_BUFFER,
    BLE_HCI_WAIT_SCAN_PARAMS,
    BLE_HCI_WAIT_SCAN_ENABLE,
    BLE_HCI_SCANNING,
    BLE_HCI_WAIT_EXT_ADV_PARAMS,
    BLE_HCI_WAIT_EXT_ADV_DATA,
    BLE_HCI_WAIT_EXT_SCAN_RSP,
    BLE_HCI_WAIT_EXT_ADV_ENABLE,
    BLE_HCI_WAIT_EXT_SCAN_PARAMS,
    BLE_HCI_WAIT_EXT_SCAN_ENABLE,
    BLE_HCI_WAIT_SCAN_DISABLE,
    BLE_HCI_ERROR
};

/* One procedure at a time.  The sequence selects which command follows the
 * one the controller just completed. */
enum ble_hci_seq {
    BLE_HCI_SEQ_NONE = 0,
    BLE_HCI_SEQ_ADV,
    BLE_HCI_SEQ_SCAN,
    BLE_HCI_SEQ_EXT_ADV,
    BLE_HCI_SEQ_EXT_SCAN,
    BLE_HCI_SEQ_PROBE
};

typedef struct {
    cmi_t cmi;
    cmi_stream_t rx;

    /* Optional consumer for controller ACL packets.  ble_hci_poll() owns the
     * single H:4 stream, so ACL data must be handed off here instead of
     * letting a second layer pump the same ring.  A negative return puts the
     * link into BLE_HCI_ERROR. */
    int (*acl_cb)(void *arg, const uint8_t *pkt, uint16_t len);
    void *acl_arg;

    enum ble_hci_state state;
    enum ble_hci_seq seq;
    uint16_t pending_opcode;
    uint8_t last_status;
    uint32_t disconnects;
    uint8_t last_disconn_reason;

    uint8_t version[8];   /* hci_version, hci_revision(2), lmp_version,
                             manufacturer(2), lmp_subversion(2) */
    uint8_t bd_addr[6];   /* HCI order: LSB first */

    /* Controller capabilities (ble_hci_probe_caps). */
    uint8_t  le_features[8];
    uint8_t  caps_valid;      /* both feature and buffer reads succeeded */
    uint8_t  caps_status;     /* HCI status of a failed capability read */
    uint16_t le_acl_mtu;
    uint8_t  le_max_pkt;
    uint8_t  le_num_pkts;

    /* The ring driver keeps a pointer to a deferred frame, so the command
     * buffer must outlive send_cmd().  Only one command is in flight. */
    uint8_t tx_frame[CMI_FRAME_HDR + BLE_HCI_MAX_PARAMS];
    uint16_t tx_frame_len;

    /* Legacy advertising payloads, zero-padded to 31 bytes. */
    uint8_t adv_data[BLE_HCI_ADV_DATA];
    uint8_t adv_len;
    uint8_t scan_data[BLE_HCI_ADV_DATA];
    uint8_t scan_len;

    /* Extended advertising payloads (raw AD structures). */
    uint8_t ext_adv_data[BLE_HCI_EXT_ADV_DATA];
    uint16_t ext_adv_len;
    uint8_t ext_scan_data[BLE_HCI_EXT_ADV_DATA];
    uint16_t ext_scan_len;

    uint8_t active_scan;
    uint8_t filter_dup;
    uint8_t ext_adv;          /* the running procedure is extended */
    uint8_t ext_scan;

    /* Last LE Advertising Report seen while advertising or scanning.
     * For an extended report only the first 31 data bytes are kept; the
     * report itself may be longer and `last_adv_data_len` is clamped. */
    uint32_t adv_reports;
    uint32_t scan_responses;
    uint8_t  last_report_ext;
    uint8_t  last_adv_type;        /* legacy: 0x00..0x04 */
    uint16_t last_adv_events;      /* extended: event type bit field */
    uint8_t  last_adv_addr_type;
    uint8_t  last_adv_addr[6];
    uint8_t  last_adv_phy;         /* extended: primary PHY */
    uint8_t  last_adv_sid;         /* extended: advertising set id */
    int8_t   last_adv_tx_power;    /* extended: 0x7f = unavailable */
    uint8_t  last_adv_data_len;
    uint8_t  last_adv_data[BLE_HCI_ADV_DATA];
    int8_t   last_adv_rssi;

    /* LE Connection Complete, when a central connects. */
    uint16_t conn_handle;
    uint8_t  conn_role;
    uint8_t  conn_peer_addr_type;
    uint8_t  conn_peer_addr[6];
    uint16_t conn_interval;
    uint16_t conn_latency;
    uint16_t conn_timeout;
    uint8_t  conn_clock_accuracy;

    uint32_t polls;
    uint32_t max_polls;
} ble_hci_t;

/* Attach to the host-owned C2S ring and the peer-owned S2C ring.  `init`
 * initialises the host ring with fresh magic/resync; `attach` keeps an
 * already-initialised ring (for an OS that set it up before releasing the
 * CMAC).  Both leave the peer-owned S2C ring alone. */
int ble_hci_init(ble_hci_t *b, cmi_mbox_t *out, cmi_mbox_t *in);
int ble_hci_attach(ble_hci_t *b, cmi_mbox_t *out, cmi_mbox_t *in);

/* Queue HCI Reset and enter BLE_HCI_WAIT_RESET. */
int ble_hci_start(ble_hci_t *b);
/* Warm handoff: adopt a static address and mark the controller ready. */
int ble_hci_warm_ready(ble_hci_t *b, const uint8_t addr[6]);

/* Read LE supported features and the LE ACL buffer size.  Callable in READY;
 * on success returns to READY and sets caps_valid.  A controller that
 * rejects a command leaves caps_valid at 0 instead of entering ERROR. */
int ble_hci_probe_caps(ble_hci_t *b);

/* Route controller ACL packets to a consumer.  Passing NULL detaches.  The
 * callback receives one complete H:4 packet (type 0x02) and must copy what
 * it needs before returning. */
void ble_hci_set_acl_handler(ble_hci_t *b,
                             int (*cb)(void *arg, const uint8_t *pkt,
                                       uint16_t len),
                             void *arg);

/* Start legacy advertising after READY.  `adv`/`scan` are raw AD structures
 * (up to 31 bytes each); NULL with length 0 means empty. */
int ble_hci_advertise(ble_hci_t *b,
                      const uint8_t *adv, uint8_t adv_len,
                      const uint8_t *scan, uint8_t scan_len);

/* Start legacy scanning after READY (or after stopping a scan).  `active`
 * asks the controller to send scan responses. */
int ble_hci_scan(ble_hci_t *b, int active, int filter_duplicates);

/* Start extended advertising after READY.  Allowed without a capability
 * probe; when caps_valid is set and the controller lacks LE Extended
 * Advertising the call fails with -2.  Payloads may be up to 191 bytes. */
int ble_hci_ext_advertise(ble_hci_t *b,
                          const uint8_t *adv, uint16_t adv_len,
                          const uint8_t *scan, uint16_t scan_len);

/* Start extended scanning after READY.  Same capability rule as above. */
int ble_hci_ext_scan(ble_hci_t *b, int active, int filter_duplicates);

/* Stop scanning (legacy or extended) and return to READY. */
int ble_hci_stop_scan(ble_hci_t *b);

/* Pump TX and RX.  Returns 1 when a settled state is reached (READY,
 * ADVERTISING, SCANNING or CONNECTED), 0 while work is pending, and -1 on a
 * malformed event, an error status or timeout. */
int ble_hci_poll(ble_hci_t *b);

int ble_hci_ready(const ble_hci_t *b);
int ble_hci_advertising(const ble_hci_t *b);
int ble_hci_scanning(const ble_hci_t *b);
int ble_hci_connected(const ble_hci_t *b);
int ble_hci_active(const ble_hci_t *b);
int ble_hci_ext_supported(const ble_hci_t *b);

#endif /* BLE_HCI_H */
