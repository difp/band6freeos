/*
 * cmac_cmi.h - clean-room MIT driver for the DA14697 CMI mailbox.
 *
 * Written from protocol facts recovered from the stock 1.0.6.20 payload and
 * the factory CMAC image.  No vendor source file was copied.  The reference
 * implementations for the same IP (Zephyr, hal_renesas) are Apache-2.0 and
 * are deliberately not used.
 *
 * Wire formats are direction-asymmetric, proven from the stock TX wrapper
 * at payload 0x1410ec and the CMAC TX path at image 0x1d86:
 *
 *   host -> CMAC:  05 | a0(2) | a1(2) | a2(2) | len(2) | payload[len]
 *   CMAC -> host:  04 | event | plen | params        (H:4 event)
 *                  02 | handle(2) | len(2) | data    (H:4 ACL)
 *
 * All multi-byte fields are little-endian.  The vendor frame carries HCI
 * opcodes or vendor message IDs in a0; the reply direction is plain H:4.
 */
#ifndef CMAC_CMI_H
#define CMAC_CMI_H

#include <stddef.h>
#include <stdint.h>

#define CMI_MBOX_MAGIC      0xA55Au
#define CMI_MBOX_DATA       504u        /* 0x1f8 payload bytes per ring */
#define CMI_TYPE_MSG        0x05u
#define CMI_FRAME_HDR       9u          /* type + a0 + a1 + a2 + len */
#define CMI_MAX_PAYLOAD     0xFFFFu

#define CMI_FLAG_RESYNC     0x0008u     /* consumer: rd := wr, then clear */
#define CMI_FLAG_TX_PENDING 0x0010u     /* producer: deferred write pending */

/* Transport classes in the vendor frame, host -> CMAC.  The CMAC -> host
 * direction does *not* use this envelope: the controller emits ordinary H:4
 * packets (0x04 event, 0x02 ACL, ...) into the same byte ring.  See
 * docs/cmi-hci-transport.md section 6. */
#define CMI_CLASS_ACL       0x0801u
#define CMI_CLASS_SCO       0x0802u
#define CMI_CLASS_ISO       0x0803u
#define CMI_CLASS_LE_ISO    0x0804u
#define CMI_CLASS_CMD       0x0805u
#define CMI_CLASS_EVT       0x0806u
#define CMI_CLASS_VENDOR    0x0807u

/* H:4 packet types the CMAC can emit into the S2C ring. */
#define CMI_H4_CMD          0x01u
#define CMI_H4_ACL          0x02u
#define CMI_H4_SCO          0x03u
#define CMI_H4_EVT          0x04u
#define CMI_H4_ISO          0x05u

#define CMI_H4_HDR_MAX      4u
/* LE event/ACL packets fit; a classic ACL larger than this is rejected. */
#define CMI_H4_PKT_MAX      512u

typedef struct {
    uint8_t  pkt[CMI_H4_PKT_MAX];
    uint16_t pkt_len;
    uint8_t  type;
    uint8_t  hdr[CMI_H4_HDR_MAX];
    uint8_t  hdr_len;
    uint8_t  hdr_got;
    uint16_t payload_len;
    uint16_t payload_got;
    uint8_t  state;
} cmi_stream_t;

typedef struct {
    uint8_t  code;        /* HCI event code, e.g. 0x0e Command Complete */
    uint16_t plen;        /* event parameter length */
    const uint8_t *params;
} cmi_event_t;

typedef struct {
    uint8_t  num_packets;
    uint16_t opcode;
    uint8_t  status;
    const uint8_t *params;  /* first return parameter (status is params[0]) */
    uint16_t params_len;
} cmi_cmd_complete_t;

#define CMI_EVT_LE_META         0x3Eu
#define CMI_LE_CONN_COMPLETE    0x01u
#define CMI_LE_ADV_REPORT       0x02u
#define CMI_LE_EXT_ADV_REPORT   0x0Du

/* LE Meta event (HCI event 0x3e).  `params` excludes the subevent code. */
typedef struct {
    uint8_t code;
    uint16_t plen;
    const uint8_t *params;
} cmi_le_meta_t;

/* LE Connection Complete (subevent 0x01), legacy 18-byte form. */
typedef struct {
    uint8_t  status;
    uint16_t handle;          /* 12-bit connection handle */
    uint8_t  role;
    uint8_t  peer_addr_type;
    uint8_t  peer_addr[6];
    uint16_t interval;        /* 1.25 ms units */
    uint16_t latency;
    uint16_t timeout;         /* 10 ms units */
    uint8_t  clock_accuracy;
} cmi_le_conn_complete_t;

/* One legacy LE Advertising Report (subevent 0x02).  `data` points into the
 * event buffer and is valid until the next stream byte is fed. */
typedef struct {
    uint8_t  event_type;
    uint8_t  addr_type;
    uint8_t  addr[6];
    uint8_t  data_len;
    const uint8_t *data;
    int8_t   rssi;
} cmi_le_adv_report_t;

/* One report inside an LE Extended Advertising Report (subevent 0x0d).
 *
 * The event can carry several reports back to back; `offset` selects one of
 * them relative to the subevent parameters, and `next_offset` is the offset
 * of the following report (0 when this was the last one).  `data` points
 * into the event buffer and stays valid until the next stream byte is fed.
 */
typedef struct {
    uint8_t  num_reports;     /* from the event header, same for every report */
    uint16_t event_type;      /* bit0 connectable, bit1 scannable, bit3 scan rsp */
    uint8_t  addr_type;
    uint8_t  addr[6];
    uint8_t  primary_phy;
    uint8_t  secondary_phy;
    uint8_t  sid;
    int8_t   tx_power;        /* 0x7f means "not available" */
    int8_t   rssi;
    uint16_t periodic_interval;
    uint8_t  direct_addr_type;
    uint8_t  direct_addr[6];
    uint8_t  data_len;
    const uint8_t *data;
    uint16_t next_offset;
} cmi_le_ext_adv_report_t;

/* One H:4 ACL packet (type 0x02).  `data` is the ACL payload; for the first
 * fragment (pb 0 or 2) it starts with the 4-byte L2CAP header. */
typedef struct {
    uint16_t handle;          /* 12-bit connection handle */
    uint8_t  pb;              /* 0 first, 1 continuation, 2 first (flushable) */
    uint8_t  bc;              /* broadcast flag */
    const uint8_t *data;
    uint16_t data_len;
} cmi_acl_pkt_t;

/* Reassemble one L2CAP PDU from ACL fragments.  The buffer is sized for the
 * largest ACL packet the stream layer accepts. */
typedef struct {
    uint8_t  buf[CMI_H4_PKT_MAX];
    uint16_t len;             /* expected L2CAP length + 4-byte header */
    uint16_t got;
    uint16_t handle;
    uint16_t cid;
    uint8_t  active;
} cmi_l2cap_rx_t;

/* One 0x200-byte shared-memory block. */
typedef struct {
    volatile uint16_t magic;
    volatile uint16_t flags;
    volatile uint16_t wr;
    volatile uint16_t rd;
    volatile uint8_t  data[CMI_MBOX_DATA];
} cmi_mbox_t;

typedef void (*cmi_cb_t)(void *arg);

typedef struct {
    cmi_mbox_t *out;        /* this side produces here (peer consumes) */
    cmi_mbox_t *in;         /* peer produces here (this side consumes) */

    uint8_t  *rx_buf;
    uint16_t  rx_len;
    uint16_t  rx_got;
    cmi_cb_t  rx_cb;
    void     *rx_arg;

    const uint8_t *tx_buf;
    uint16_t  tx_len;
    cmi_cb_t  tx_cb;
    void     *tx_arg;

    cmi_cb_t  kick_cb;      /* doorbell after this side enqueues a frame */
    void     *kick_arg;

    uint32_t  irq_count;
} cmi_t;

/* Attach to two blocks without touching their contents. */
void cmi_attach(cmi_t *c, cmi_mbox_t *out, cmi_mbox_t *in);

/* Install the doorbell called after a frame is written to `out`. */
void cmi_set_kick(cmi_t *c, cmi_cb_t cb, void *arg);

/* Initialise one block as its owner: magic, resync flag, empty ring. */
void cmi_ring_init(cmi_mbox_t *m);

/* Attach and initialise the *out* block (the block this side owns). */
void cmi_init(cmi_t *c, cmi_mbox_t *out, cmi_mbox_t *in);

/* True once the peer has written its magic. */
int cmi_ready(const cmi_t *c);

/* Queue a whole frame.  Returns 0 if deferred (TX_PENDING set). */
int cmi_write(cmi_t *c, const uint8_t *buf, uint16_t len,
              cmi_cb_t cb, void *arg);

/* Arm a read of exactly len bytes, then run the consumer once. */
void cmi_arm_read(cmi_t *c, uint8_t *dst, uint16_t len,
                  cmi_cb_t cb, void *arg);

/* Consumer pump and interrupt entry. */
void cmi_pump(cmi_t *c);
void cmi_isr(cmi_t *c);

/* Convenience wrapper for an HCI command: a0 = 0x0805, a1 = connection
 * index, a2 = opcode, payload = HCI parameters.  This is the *internal*
 * M33 app <-> ble_mgr envelope; it is not what the CMAC mailbox reads. */
size_t cmi_pack_cmd(uint16_t opcode, uint16_t conn,
                    const uint8_t *params, uint16_t len,
                    uint8_t *out, size_t cap);

/* Plain H:4 command packet, which is what the CMAC mailbox consumer
 * (factory image 0x995c) actually parses:
 *
 *     01 | opcode(2) | plen(1) | params[plen]
 *
 * The parser reads the type byte as the channel (0x01 command, 0x02 ACL),
 * then a 3- or 4-byte header, validates the opcode against the HCI length
 * table at image 0x1597c and length-checks the payload.  The `05|a0|a1|a2|
 * len` envelope belongs to the stock M33-side queue, one layer above. */
size_t cmi_pack_h4_cmd(uint16_t opcode, const uint8_t *params, uint16_t len,
                       uint8_t *out, size_t cap);

/* Reassemble the CMAC -> host H:4 byte stream.  Feed one byte at a time;
 * returns 1 when a complete packet is in s->pkt/s->pkt_len, 0 when more
 * bytes are needed, -1 on an unknown type or an oversized frame.  The
 * caller must consume/copy the packet before feeding the next byte. */
void cmi_stream_init(cmi_stream_t *s);
int cmi_stream_feed(cmi_stream_t *s, uint8_t byte);

/* Drain bytes from the peer-owned input ring until one H:4 packet is
 * complete (1), the ring is empty (0), or the stream is malformed (-1). */
int cmi_stream_pump(cmi_t *c, cmi_stream_t *s);

/* Validate an H:4 event packet and split out code/plen/params. */
int cmi_event_parse(const uint8_t *pkt, uint16_t len, cmi_event_t *ev);

/* Split a Command Complete event (0x0e) into num_packets/opcode/params.
 * `params` points at the return parameters; params[0] is the status when
 * params_len >= 1. */
int cmi_cmd_complete_parse(const cmi_event_t *ev, cmi_cmd_complete_t *cc);

/* Split event 0x3e into subevent code and subevent parameters. */
int cmi_le_meta_parse(const cmi_event_t *ev, cmi_le_meta_t *meta);

/* Decode LE Connection Complete (0x01) and one legacy Advertising Report
 * (0x02).  Both reject short or oversized parameter blocks. */
int cmi_le_conn_complete_parse(const cmi_le_meta_t *meta,
                               cmi_le_conn_complete_t *cc);
int cmi_le_adv_report_parse(const cmi_le_meta_t *meta,
                            cmi_le_adv_report_t *rep);

/* Decode one report of an LE Extended Advertising Report (0x0d).  `offset`
 * is a byte offset into meta->params (0 for the first report); the function
 * rejects out-of-range offsets and reports that overrun the event. */
int cmi_le_ext_adv_report_parse(const cmi_le_meta_t *meta, uint16_t offset,
                                cmi_le_ext_adv_report_t *rep);

/* Split one H:4 ACL packet and its 4-byte header (handle/pb/bc/length). */
int cmi_acl_parse(const uint8_t *pkt, uint16_t len, cmi_acl_pkt_t *out);

/* Feed one ACL packet into the L2CAP reassembler.  Returns 1 when a whole
 * L2CAP PDU is in `pdu`/`pdu_len`, 0 when more fragments are needed, and -1
 * on a malformed packet, a handle change or an oversized PDU. */
int cmi_l2cap_feed(cmi_l2cap_rx_t *rx, const cmi_acl_pkt_t *pkt,
                   const uint8_t **pdu, uint16_t *pdu_len);

/* Frame helpers. */
size_t cmi_pack(uint16_t a0, uint16_t a1, uint16_t a2,
                const uint8_t *payload, uint16_t len,
                uint8_t *out, size_t cap);
size_t cmi_frame_len(const uint8_t *hdr);
int cmi_unpack(const uint8_t *frame, size_t len,
               uint16_t *a0, uint16_t *a1, uint16_t *a2,
               const uint8_t **payload, uint16_t *plen);

#endif /* CMAC_CMI_H */
