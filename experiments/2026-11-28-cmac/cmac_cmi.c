/*
 * cmac_cmi.c - clean-room MIT implementation of the DA14697 CMI mailbox.
 *
 * Facts encoded here (see docs/cmi-hci-transport.md for the evidence):
 *   - ring capacity 504, producer needs free > len;
 *   - consumer copies byte-by-byte and wraps at 504;
 *   - flags bit3 = resync (rd := wr, then clear), bit4 = deferred write;
 *   - frame = 05 | a0 | a1 | a2 | len | payload.
 *
 * Ownership: `out` is the block this side produces (and initialises with
 * 0xa55a); `in` is the peer's block.  The host produces into c2s
 * (0x008501e8) and consumes s2c (0x0084ffe8); the CMAC is the mirror.
 *
 * The code is intentionally small and dependency-free so it can be dropped
 * into RebbleOS on the DA14697 M33 side.
 */
#include "cmac_cmi.h"

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint16_t ring_free(const cmi_mbox_t *m)
{
    uint16_t wr = m->wr;
    uint16_t rd = m->rd;

    if (wr < rd)
        return (uint16_t)(rd - wr - 1u);
    return (uint16_t)(CMI_MBOX_DATA - wr + rd);
}

static void ring_copy_in(cmi_mbox_t *m, const uint8_t *src, uint16_t len)
{
    uint16_t wr = m->wr;
    uint16_t i;

    for (i = 0; i < len; i++) {
        m->data[wr] = src[i];
        wr = (uint16_t)((wr + 1u) % CMI_MBOX_DATA);
    }
    m->wr = wr;
}

static uint16_t ring_copy_out(cmi_mbox_t *m, uint8_t *dst, uint16_t len)
{
    uint16_t rd = m->rd;
    uint16_t n = 0;

    while (n < len && rd != m->wr) {
        dst[n++] = m->data[rd];
        rd = (uint16_t)((rd + 1u) % CMI_MBOX_DATA);
    }
    m->rd = rd;
    return n;
}

void cmi_attach(cmi_t *c, cmi_mbox_t *out, cmi_mbox_t *in)
{
    c->out = out;
    c->in = in;
    c->rx_buf = NULL;
    c->rx_len = 0;
    c->rx_got = 0;
    c->rx_cb = NULL;
    c->rx_arg = NULL;
    c->tx_buf = NULL;
    c->tx_len = 0;
    c->tx_cb = NULL;
    c->tx_arg = NULL;
    c->kick_cb = NULL;
    c->kick_arg = NULL;
    c->irq_count = 0;
}

void cmi_set_kick(cmi_t *c, cmi_cb_t cb, void *arg)
{
    c->kick_cb = cb;
    c->kick_arg = arg;
}

void cmi_ring_init(cmi_mbox_t *m)
{
    uint16_t i;

    m->magic = CMI_MBOX_MAGIC;
    m->flags = CMI_FLAG_RESYNC;
    m->wr = 0;
    m->rd = 0;
    for (i = 0; i < CMI_MBOX_DATA; i++)
        m->data[i] = 0;
}

void cmi_init(cmi_t *c, cmi_mbox_t *out, cmi_mbox_t *in)
{
    cmi_attach(c, out, in);
    cmi_ring_init(out);
}

int cmi_ready(const cmi_t *c)
{
    return c->in->magic == CMI_MBOX_MAGIC;
}

static void kick(cmi_t *c)
{
    /* On hardware this triggers the PDC / CMAC2SYS interrupt. */
    if (c->kick_cb != NULL)
        c->kick_cb(c->kick_arg);
}

static int retry_deferred(cmi_t *c)
{
    const uint8_t *buf;
    uint16_t len;
    cmi_cb_t cb;
    void *arg;

    if (!(c->out->flags & CMI_FLAG_TX_PENDING))
        return 0;
    /* The peer clears bit 3 after it has snapped rd := wr.  Writing before
     * that would be discarded by its resync, so keep the deferred frame. */
    if (c->out->flags & CMI_FLAG_RESYNC)
        return 0;
    buf = c->tx_buf;
    len = c->tx_len;
    cb = c->tx_cb;
    arg = c->tx_arg;
    if (buf == NULL || len == 0)
        return 0;
    if (ring_free(c->out) <= len)
        return 0;

    ring_copy_in(c->out, buf, len);
    c->out->flags &= (uint16_t)~CMI_FLAG_TX_PENDING;
    c->tx_buf = NULL;
    c->tx_len = 0;
    c->tx_cb = NULL;
    c->tx_arg = NULL;
    if (cb != NULL)
        cb(arg);
    kick(c);
    return 1;
}

int cmi_write(cmi_t *c, const uint8_t *buf, uint16_t len,
              cmi_cb_t cb, void *arg)
{
    if (buf == NULL || len == 0 || len >= CMI_MBOX_DATA)
        return -1;

    if (ring_free(c->out) <= len || (c->out->flags & CMI_FLAG_RESYNC)) {
        c->tx_buf = buf;
        c->tx_len = len;
        c->tx_cb = cb;
        c->tx_arg = arg;
        c->out->flags |= CMI_FLAG_TX_PENDING;
        return 0;
    }

    ring_copy_in(c->out, buf, len);
    c->out->flags &= (uint16_t)~CMI_FLAG_TX_PENDING;
    if (cb != NULL)
        cb(arg);
    kick(c);
    return 1;
}

void cmi_pump(cmi_t *c)
{
    cmi_cb_t cb;
    void *arg;

    if (c->in->magic != CMI_MBOX_MAGIC)
        return;

    if (c->in->flags & CMI_FLAG_RESYNC) {
        c->in->rd = c->in->wr;
        c->in->flags &= (uint16_t)~CMI_FLAG_RESYNC;
    }

    if (c->rx_buf != NULL && c->rx_got < c->rx_len) {
        uint16_t want = (uint16_t)(c->rx_len - c->rx_got);
        c->rx_got = (uint16_t)(c->rx_got +
                    ring_copy_out(c->in, c->rx_buf + c->rx_got, want));
    }

    if (c->rx_buf != NULL && c->rx_got == c->rx_len) {
        cb = c->rx_cb;
        arg = c->rx_arg;
        c->rx_buf = NULL;
        c->rx_len = 0;
        c->rx_got = 0;
        c->rx_cb = NULL;
        c->rx_arg = NULL;
        if (cb != NULL)
            cb(arg);
    }

    if (c->out->flags & CMI_FLAG_TX_PENDING)
        (void)retry_deferred(c);
}

void cmi_arm_read(cmi_t *c, uint8_t *dst, uint16_t len,
                  cmi_cb_t cb, void *arg)
{
    c->rx_buf = dst;
    c->rx_len = len;
    c->rx_got = 0;
    c->rx_cb = cb;
    c->rx_arg = arg;
    cmi_pump(c);
}

void cmi_isr(cmi_t *c)
{
    c->irq_count++;
    cmi_pump(c);
}

size_t cmi_pack_cmd(uint16_t opcode, uint16_t conn,
                    const uint8_t *params, uint16_t len,
                    uint8_t *out, size_t cap)
{
    return cmi_pack(CMI_CLASS_CMD, conn, opcode, params, len, out, cap);
}

size_t cmi_pack_h4_cmd(uint16_t opcode, const uint8_t *params, uint16_t len,
                       uint8_t *out, size_t cap)
{
    size_t need = 4u + (size_t)len;

    if (out == NULL || cap < need || len > 0xFFu)
        return 0;
    out[0] = CMI_H4_CMD;
    put16(out + 1, opcode);
    out[3] = (uint8_t)len;
    for (size_t i = 0; i < len; i++)
        out[4 + i] = params[i];
    return need;
}

static uint8_t h4_hdr_len(uint8_t type)
{
    switch (type) {
    case CMI_H4_CMD:
    case CMI_H4_SCO:
        return 3;
    case CMI_H4_ACL:
    case CMI_H4_ISO:
        return 4;
    case CMI_H4_EVT:
        return 2;
    default:
        return 0;
    }
}

static uint16_t h4_payload_len(uint8_t type, const uint8_t *hdr)
{
    switch (type) {
    case CMI_H4_CMD:
    case CMI_H4_SCO:
        return hdr[2];
    case CMI_H4_ACL:
    case CMI_H4_ISO:
        return (uint16_t)((uint16_t)hdr[2] | ((uint16_t)hdr[3] << 8));
    case CMI_H4_EVT:
        return hdr[1];
    default:
        return 0;
    }
}

void cmi_stream_init(cmi_stream_t *s)
{
    uint16_t i;

    s->pkt_len = 0;
    s->type = 0;
    s->hdr_len = 0;
    s->hdr_got = 0;
    s->payload_len = 0;
    s->payload_got = 0;
    s->state = 0;
    for (i = 0; i < CMI_H4_HDR_MAX; i++)
        s->hdr[i] = 0;
}

int cmi_stream_feed(cmi_stream_t *s, uint8_t byte)
{
    switch (s->state) {
    case 0: /* type */
        s->type = byte;
        s->hdr_len = h4_hdr_len(byte);
        if (s->hdr_len == 0)
            return -1;
        s->pkt[0] = byte;
        s->pkt_len = 1;
        s->hdr_got = 0;
        s->state = 1;
        return 0;
    case 1: /* header */
        s->pkt[s->pkt_len++] = byte;
        s->hdr[s->hdr_got++] = byte;
        if (s->hdr_got < s->hdr_len)
            return 0;
        s->payload_len = h4_payload_len(s->type, s->hdr);
        s->payload_got = 0;
        if ((uint16_t)(1u + s->hdr_len + s->payload_len) > CMI_H4_PKT_MAX)
            return -1;
        if (s->payload_len == 0) {
            s->state = 0;
            return 1;
        }
        s->state = 2;
        return 0;
    case 2: /* payload */
        s->pkt[s->pkt_len++] = byte;
        s->payload_got++;
        if (s->payload_got == s->payload_len) {
            s->state = 0;
            return 1;
        }
        return 0;
    default:
        return -1;
    }
}

static int ring_pop_byte(cmi_mbox_t *m, uint8_t *out)
{
    uint16_t rd = m->rd;

    if (rd == m->wr)
        return 0;
    *out = m->data[rd];
    m->rd = (uint16_t)((rd + 1u) % CMI_MBOX_DATA);
    return 1;
}

int cmi_stream_pump(cmi_t *c, cmi_stream_t *s)
{
    uint8_t byte;
    int rc;

    if (c == NULL || s == NULL || c->in == NULL)
        return -1;
    if (c->in->magic != CMI_MBOX_MAGIC)
        return 0;
    for (;;) {
        if (!ring_pop_byte(c->in, &byte))
            return 0;
        rc = cmi_stream_feed(s, byte);
        if (rc < 0)
            return -1;
        if (rc == 1)
            return 1;
    }
}

int cmi_event_parse(const uint8_t *pkt, uint16_t len, cmi_event_t *ev)
{
    uint16_t plen;

    if (pkt == NULL || ev == NULL || len < 3 || pkt[0] != CMI_H4_EVT)
        return -1;
    plen = pkt[2];
    if ((uint32_t)plen + 3u != len)
        return -1;
    ev->code = pkt[1];
    ev->plen = plen;
    ev->params = pkt + 3;
    return 0;
}

int cmi_cmd_complete_parse(const cmi_event_t *ev, cmi_cmd_complete_t *cc)
{
    if (ev == NULL || cc == NULL || ev->code != 0x0Eu || ev->plen < 3)
        return -1;
    cc->num_packets = ev->params[0];
    cc->opcode = (uint16_t)((uint16_t)ev->params[1] |
                            ((uint16_t)ev->params[2] << 8));
    cc->params = ev->params + 3;
    cc->params_len = (uint16_t)(ev->plen - 3u);
    cc->status = cc->params_len > 0 ? cc->params[0] : 0xFFu;
    return 0;
}

int cmi_le_meta_parse(const cmi_event_t *ev, cmi_le_meta_t *meta)
{
    if (ev == NULL || meta == NULL || ev->code != CMI_EVT_LE_META ||
        ev->plen < 1)
        return -1;
    meta->code = ev->params[0];
    meta->params = ev->params + 1;
    meta->plen = (uint16_t)(ev->plen - 1u);
    return 0;
}

int cmi_le_conn_complete_parse(const cmi_le_meta_t *meta,
                               cmi_le_conn_complete_t *cc)
{
    const uint8_t *p;

    if (meta == NULL || cc == NULL || meta->code != CMI_LE_CONN_COMPLETE ||
        meta->plen < 18)
        return -1;
    p = meta->params;
    cc->status = p[0];
    cc->handle = (uint16_t)(((uint16_t)p[1] | ((uint16_t)p[2] << 8)) &
                            0x0FFFu);
    cc->role = p[3];
    cc->peer_addr_type = p[4];
    for (uint8_t i = 0; i < 6; i++)
        cc->peer_addr[i] = p[5 + i];
    cc->interval = (uint16_t)((uint16_t)p[11] | ((uint16_t)p[12] << 8));
    cc->latency = (uint16_t)((uint16_t)p[13] | ((uint16_t)p[14] << 8));
    cc->timeout = (uint16_t)((uint16_t)p[15] | ((uint16_t)p[16] << 8));
    cc->clock_accuracy = p[17];
    return 0;
}

int cmi_le_adv_report_parse(const cmi_le_meta_t *meta,
                            cmi_le_adv_report_t *rep)
{
    const uint8_t *p;
    uint8_t len;

    if (meta == NULL || rep == NULL || meta->code != CMI_LE_ADV_REPORT ||
        meta->plen < 11)
        return -1;
    p = meta->params;
    len = p[9];
    /* num(1) type(1) addr_type(1) addr(6) len(1) data(len) rssi(1) */
    if ((uint16_t)(11u + len) > meta->plen)
        return -1;
    rep->event_type = p[1];
    rep->addr_type = p[2];
    for (uint8_t i = 0; i < 6; i++)
        rep->addr[i] = p[3 + i];
    rep->data_len = len;
    rep->data = p + 10;
    rep->rssi = (int8_t)p[10 + len];
    return 0;
}

int cmi_le_ext_adv_report_parse(const cmi_le_meta_t *meta, uint16_t offset,
                                cmi_le_ext_adv_report_t *rep)
{
    const uint8_t *p;
    uint16_t next;
    uint8_t len;
    uint8_t i;

    if (meta == NULL || rep == NULL || meta->code != CMI_LE_EXT_ADV_REPORT ||
        meta->plen < 1)
        return -1;
    /* params[0] is num_reports; `offset` is relative to the first report. */
    if ((uint32_t)offset + 1u + 24u > meta->plen)
        return -1;

    p = meta->params + 1 + offset;
    rep->num_reports = meta->params[0];
    rep->event_type = get16(p);
    rep->addr_type = p[2];
    for (i = 0; i < 6; i++)
        rep->addr[i] = p[3 + i];
    rep->primary_phy = p[9];
    rep->secondary_phy = p[10];
    rep->sid = p[11];
    rep->tx_power = (int8_t)p[12];
    rep->rssi = (int8_t)p[13];
    rep->periodic_interval = get16(p + 14);
    rep->direct_addr_type = p[16];
    for (i = 0; i < 6; i++)
        rep->direct_addr[i] = p[17 + i];
    len = p[23];
    next = (uint16_t)(offset + 24u + len);
    if (next > meta->plen)
        return -1;
    rep->data_len = len;
    rep->data = p + 24;
    /* `next` is relative to the first report; add the num_reports byte. */
    rep->next_offset = ((uint32_t)next + 1u < meta->plen) ? next : 0;
    return 0;
}

int cmi_acl_parse(const uint8_t *pkt, uint16_t len, cmi_acl_pkt_t *out)
{
    uint16_t word;
    uint16_t dlen;

    if (pkt == NULL || out == NULL || len < 5 || pkt[0] != CMI_H4_ACL)
        return -1;
    word = get16(pkt + 1);
    dlen = get16(pkt + 3);
    if ((uint32_t)dlen + 5u != len)
        return -1;
    out->handle = (uint16_t)(word & 0x0FFFu);
    out->pb = (uint8_t)((word >> 12) & 0x03u);
    out->bc = (uint8_t)((word >> 14) & 0x03u);
    out->data = pkt + 5;
    out->data_len = dlen;
    return 0;
}

static void copy_bytes(uint8_t *dst, const uint8_t *src, uint16_t len)
{
    uint16_t i;

    for (i = 0; i < len; i++)
        dst[i] = src[i];
}

int cmi_l2cap_feed(cmi_l2cap_rx_t *rx, const cmi_acl_pkt_t *pkt,
                   const uint8_t **pdu, uint16_t *pdu_len)
{
    uint16_t l2len;

    if (rx == NULL || pkt == NULL || pdu == NULL || pdu_len == NULL)
        return -1;

    if (pkt->pb == 1) {                 /* continuation fragment */
        if (!rx->active || pkt->handle != rx->handle)
            return -1;
        if ((uint32_t)rx->got + pkt->data_len > rx->len)
            return -1;
        copy_bytes(rx->buf + rx->got, pkt->data, pkt->data_len);
        rx->got = (uint16_t)(rx->got + pkt->data_len);
        if (rx->got < rx->len)
            return 0;
        rx->active = 0;
        *pdu = rx->buf;
        *pdu_len = rx->len;
        return 1;
    }

    if (pkt->pb != 0 && pkt->pb != 2)
        return -1;
    if (pkt->data_len < 4)
        return -1;
    l2len = get16(pkt->data);
    if ((uint32_t)l2len + 4u > sizeof(rx->buf))
        return -1;
    if (pkt->data_len > (uint16_t)(l2len + 4u))
        return -1;

    rx->handle = pkt->handle;
    rx->cid = get16(pkt->data + 2);
    rx->len = (uint16_t)(l2len + 4u);
    rx->got = pkt->data_len;
    copy_bytes(rx->buf, pkt->data, pkt->data_len);
    rx->active = 1;
    if (rx->got == rx->len) {
        rx->active = 0;
        *pdu = rx->buf;
        *pdu_len = rx->len;
        return 1;
    }
    return 0;
}

size_t cmi_pack(uint16_t a0, uint16_t a1, uint16_t a2,
                const uint8_t *payload, uint16_t len,
                uint8_t *out, size_t cap)
{
    size_t need = (size_t)CMI_FRAME_HDR + len;
    size_t i;

    if (out == NULL || cap < need || len > CMI_MAX_PAYLOAD)
        return 0;
    out[0] = CMI_TYPE_MSG;
    put16(out + 1, a0);
    put16(out + 3, a1);
    put16(out + 5, a2);
    put16(out + 7, len);
    for (i = 0; i < len; i++)
        out[CMI_FRAME_HDR + i] = payload[i];
    return need;
}

size_t cmi_frame_len(const uint8_t *hdr)
{
    if (hdr == NULL || hdr[0] != CMI_TYPE_MSG)
        return 0;
    return (size_t)CMI_FRAME_HDR + get16(hdr + 7);
}

int cmi_unpack(const uint8_t *frame, size_t len,
               uint16_t *a0, uint16_t *a1, uint16_t *a2,
               const uint8_t **payload, uint16_t *plen)
{
    uint16_t n;

    if (frame == NULL || len < CMI_FRAME_HDR || frame[0] != CMI_TYPE_MSG)
        return -1;
    n = get16(frame + 7);
    if ((size_t)CMI_FRAME_HDR + n != len)
        return -1;
    if (a0 != NULL)
        *a0 = get16(frame + 1);
    if (a1 != NULL)
        *a1 = get16(frame + 3);
    if (a2 != NULL)
        *a2 = get16(frame + 5);
    if (payload != NULL)
        *payload = frame + CMI_FRAME_HDR;
    if (plen != NULL)
        *plen = n;
    return 0;
}
