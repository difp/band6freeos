/*
 * Host test for the MIT ATT client and GATT discovery.
 *
 * A simulated controller exposes the CMAC->host H:4 ACL stream and an ATT
 * server behind it.  The test checks framing, L2CAP reassembly, ATT request
 * bytes, service/characteristic discovery, reads, writes, errors and
 * notifications.  Nothing here touches the band.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_att.h"
#include "cmac_cmi.h"

#include <stdio.h>
#include <string.h>

#define CONN_HANDLE 0x0040u

static int failures;
static int checks;

static uint8_t last_frame[CMI_FRAME_HDR + 4 + BLE_ATT_MAX_PDU];
static uint16_t last_frame_len;
static uint16_t last_acl_handle;
static uint8_t last_att_opcode;
static uint8_t last_att_pdu[BLE_ATT_MAX_PDU];
static uint16_t last_att_len;

/* Simulated server knobs. */
static int server_mode;          /* 0 normal, 1 paginated, 2 no MTU, 3 indication */
static int server_mtu;
static int confirmations;

static void check(const char *what, int ok)
{
    checks++;
    printf("  %s: %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok)
        failures++;
}

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}

static void peer_init(cmi_mbox_t *m)
{
    memset(m, 0, sizeof(*m));
    m->magic = CMI_MBOX_MAGIC;
}

/* A running peer owns its block: magic and an empty ring, no resync. */
static void peer_ring_init(cmi_mbox_t *m)
{
    cmi_ring_init(m);
    m->flags &= (uint16_t)~CMI_FLAG_RESYNC;
}

static void peer_send(cmi_mbox_t *m, const uint8_t *pkt, uint16_t len)
{
    uint16_t wr = m->wr;
    uint16_t i;

    for (i = 0; i < len; i++) {
        m->data[wr] = pkt[i];
        wr = (uint16_t)((wr + 1u) % CMI_MBOX_DATA);
    }
    m->wr = wr;
}

static uint16_t ring_avail(const cmi_mbox_t *m)
{
    uint16_t wr = m->wr;
    uint16_t rd = m->rd;

    if (wr >= rd)
        return (uint16_t)(wr - rd);
    return (uint16_t)(CMI_MBOX_DATA - rd + wr);
}

/* Take one complete vendor frame without consuming a partial one. */
static int take_frame(cmi_mbox_t *m, uint8_t *buf, uint16_t cap,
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

/* ---- simulated controller ---------------------------------------------- */

static void send_acl_raw(cmi_mbox_t *in, uint8_t pb, const uint8_t *bytes,
                         uint16_t len)
{
    uint8_t pkt[5u + 4u + BLE_ATT_MAX_PDU];
    uint16_t word = (uint16_t)(CONN_HANDLE | ((uint16_t)pb << 12));

    pkt[0] = CMI_H4_ACL;
    put16(pkt + 1, word);
    put16(pkt + 3, len);
    memcpy(pkt + 5, bytes, len);
    peer_send(in, pkt, (uint16_t)(5u + len));
}

static void send_att(cmi_mbox_t *in, const uint8_t *pdu, uint16_t len)
{
    uint8_t l2[4u + BLE_ATT_MAX_PDU];

    put16(l2, len);
    put16(l2 + 2, BLE_ATT_CID);
    memcpy(l2 + 4, pdu, len);
    send_acl_raw(in, 0, l2, (uint16_t)(4u + len));
}

static void send_error(cmi_mbox_t *in, uint8_t req, uint16_t handle,
                       uint8_t err)
{
    uint8_t p[5];

    p[0] = BLE_ATT_OP_ERROR_RSP;
    p[1] = req;
    put16(p + 2, handle);
    p[4] = err;
    send_att(in, p, sizeof(p));
}

static void send_services(cmi_mbox_t *in, uint16_t start)
{
    uint8_t p[2 + 4 * 6];

    p[0] = BLE_ATT_OP_READ_BY_GROUP_RSP;
    p[1] = 6;
    if (server_mode == 1 && start == 0x0001) {
        /* Four services, exactly MTU-1 bytes at MTU 27. */
        put16(p + 2, 0x0001); put16(p + 4, 0x0002);
        put16(p + 6, 0x180D);
        put16(p + 8, 0x0003); put16(p + 10, 0x0004);
        put16(p + 12, 0x180F);
        put16(p + 14, 0x0005); put16(p + 16, 0x0006);
        put16(p + 18, 0x1810);
        put16(p + 20, 0x0007); put16(p + 22, 0x0008);
        put16(p + 24, 0x1812);
        send_att(in, p, 26);
        return;
    }
    if (server_mode == 1) {
        put16(p + 2, 0x0009); put16(p + 4, 0x000A);
        put16(p + 6, 0x1813);
        send_att(in, p, 8);
        return;
    }
    put16(p + 2, 0x0001); put16(p + 4, 0x000B);
    put16(p + 6, 0x180D);
    put16(p + 8, 0x0010); put16(p + 10, 0x0013);
    put16(p + 12, 0x180F);
    send_att(in, p, 14);
}

static void send_chars(cmi_mbox_t *in, uint16_t start)
{
    uint8_t p[2 + 2 * 7];

    if (server_mode == 1) {
        send_error(in, BLE_ATT_OP_READ_BY_TYPE_REQ, start,
                   BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }
    p[0] = BLE_ATT_OP_READ_BY_TYPE_RSP;
    p[1] = 7;
    if (start <= 0x000B) {
        put16(p + 2, 0x0002); p[4] = 0x10; put16(p + 5, 0x0003);
        put16(p + 7, 0x2A37);
        put16(p + 9, 0x0004); p[11] = 0x02; put16(p + 12, 0x0005);
        put16(p + 14, 0x2A38);
        send_att(in, p, 16);
    } else {
        put16(p + 2, 0x0011); p[4] = 0x12; put16(p + 5, 0x0012);
        put16(p + 7, 0x2A19);
        send_att(in, p, 9);
    }
}

/* Consume one host->CMAC ACL frame and answer it.  Returns the ATT opcode,
 * 0 when there was nothing to do, -1 on a malformed frame. */
static int serve_acl(cmi_mbox_t *out, cmi_mbox_t *in)
{
    uint8_t buf[sizeof(last_frame)];
    uint16_t total = 0;
    const uint8_t *l2;
    const uint8_t *pdu;
    uint16_t l2len;
    uint16_t plen;
    uint16_t handle;

    if (out->flags & CMI_FLAG_RESYNC)
        out->flags &= (uint16_t)~CMI_FLAG_RESYNC;
    if (!take_frame(out, buf, sizeof(buf), &total))
        return 0;
    memcpy(last_frame, buf, total);
    last_frame_len = total;

    if (total < CMI_FRAME_HDR || buf[0] != CMI_TYPE_MSG ||
        get16(buf + 1) != CMI_CLASS_ACL)
        return -1;
    handle = get16(buf + 5);
    last_acl_handle = handle;
    if (handle != CONN_HANDLE)
        return -1;
    l2 = buf + CMI_FRAME_HDR;
    l2len = (uint16_t)(total - CMI_FRAME_HDR);
    if (l2len < 5 || get16(l2 + 2) != BLE_ATT_CID)
        return -1;
    pdu = l2 + 4;
    plen = (uint16_t)(l2len - 4u);
    last_att_opcode = pdu[0];
    last_att_len = plen - 1u;
    memcpy(last_att_pdu, pdu + 1, last_att_len);

    switch (pdu[0]) {
    case BLE_ATT_OP_MTU_REQ: {
        uint8_t r[3];

        if (server_mode == 2) {
            send_error(in, BLE_ATT_OP_MTU_REQ, 0, 0x06);
            break;
        }
        r[0] = BLE_ATT_OP_MTU_RSP;
        put16(r + 1, (uint16_t)server_mtu);
        send_att(in, r, sizeof(r));
        break;
    }
    case BLE_ATT_OP_READ_BY_GROUP_REQ:
        if (server_mode == 3) {
            static const uint8_t ind[] = {
                BLE_ATT_OP_INDICATE, 0x04, 0x00, 0x2A
            };
            send_att(in, ind, sizeof(ind));
        }
        send_services(in, get16(pdu + 1));
        break;
    case BLE_ATT_OP_READ_BY_TYPE_REQ:
        send_chars(in, get16(pdu + 1));
        break;
    case BLE_ATT_OP_FIND_INFO_REQ: {
        uint8_t r[6];

        r[0] = BLE_ATT_OP_FIND_INFO_RSP;
        r[1] = 0x01;                 /* 16-bit UUID format */
        put16(r + 2, 0x0002);
        put16(r + 4, 0x2800);
        send_att(in, r, sizeof(r));
        break;
    }
    case BLE_ATT_OP_READ_REQ: {
        uint16_t h = get16(pdu + 1);

        if (h == 0x0005) {
            static const uint8_t v[] = { BLE_ATT_OP_READ_RSP, 'H', 'R', 'V' };
            send_att(in, v, sizeof(v));
        } else {
            send_error(in, BLE_ATT_OP_READ_REQ, h,
                       BLE_ATT_ERR_INVALID_HANDLE);
        }
        break;
    }
    case BLE_ATT_OP_WRITE_REQ: {
        uint8_t r[1] = { BLE_ATT_OP_WRITE_RSP };

        send_att(in, r, sizeof(r));
        break;
    }
    case BLE_ATT_OP_CONFIRM:
        confirmations++;
        break;
    default:
        return -1;
    }
    return (int)pdu[0];
}

/* ---- tests -------------------------------------------------------------- */

static void test_framing(void)
{
    cmi_mbox_t out;
    cmi_mbox_t in;
    cmi_t host;
    ble_att_t att;
    uint8_t buf[sizeof(last_frame)];
    uint16_t total = 0;

    printf("\n1. ATT request framing\n");
    peer_init(&out);
    peer_init(&in);
    cmi_init(&host, &out, &in);
    peer_ring_init(&in);
    out.flags &= (uint16_t)~CMI_FLAG_RESYNC;
    check("attach", ble_att_attach(&att, &host, CONN_HANDLE) == 0);
    check("default MTU is 23", att.mtu == 23);
    check("MTU request accepted",
          ble_att_exchange_mtu(&att, BLE_ATT_MTU_REQUEST) == 0);
    check("a second request is refused while one is in flight",
          ble_att_exchange_mtu(&att, 100) == -1);

    check("one frame queued", take_frame(&out, buf, sizeof(buf), &total) == 1);
    check("frame length", total == 16);
    check("ACL class, index 0, connection handle",
          buf[0] == 0x05 && get16(buf + 1) == CMI_CLASS_ACL &&
          get16(buf + 3) == 0 && get16(buf + 5) == CONN_HANDLE);
    check("L2CAP length and CID",
          get16(buf + 9) == 3 && get16(buf + 11) == BLE_ATT_CID);
    check("ATT exchange MTU bytes",
          buf[13] == 0x02 && get16(buf + 14) == 185);
}

static void test_reassembly(void)
{
    cmi_mbox_t out;
    cmi_mbox_t in;
    cmi_t host;
    ble_att_t att;
    uint8_t l2[4 + 21];
    uint8_t value[20];
    unsigned i;

    printf("\n2. fragmented ACL and L2CAP reassembly\n");
    peer_init(&out);
    peer_init(&in);
    cmi_init(&host, &out, &in);
    peer_ring_init(&in);
    out.flags &= (uint16_t)~CMI_FLAG_RESYNC;
    ble_att_attach(&att, &host, CONN_HANDLE);

    for (i = 0; i < sizeof(value); i++)
        value[i] = (uint8_t)(0xA0 + i);
    l2[0] = (uint8_t)(1 + sizeof(value));
    l2[1] = 0;
    l2[2] = 0x04; l2[3] = 0x00;
    l2[4] = BLE_ATT_OP_READ_RSP;
    memcpy(l2 + 5, value, sizeof(value));

    /* First fragment: L2CAP header plus eight value bytes. */
    send_acl_raw(&in, 0, l2, 12);
    check("first fragment is not enough", ble_att_poll(&att) == 0);
    /* Continuation fragment with PB = 1. */
    send_acl_raw(&in, 1, l2 + 12, (uint16_t)(sizeof(l2) - 12));
    check("second fragment completes the PDU", ble_att_poll(&att) == 1);
    check("reassembled opcode", att.msg.opcode == BLE_ATT_OP_READ_RSP);
    check("reassembled length", att.msg.len == sizeof(value));
    check("reassembled bytes", memcmp(att.msg.data, value, sizeof(value)) == 0);
}

static void test_errors(void)
{
    cmi_mbox_t out;
    cmi_mbox_t in;
    cmi_t host;
    ble_att_t att;
    uint8_t l2[8];

    printf("\n3. malformed packets are rejected\n");
    peer_init(&out);
    peer_init(&in);
    cmi_init(&host, &out, &in);
    peer_ring_init(&in);
    out.flags &= (uint16_t)~CMI_FLAG_RESYNC;
    ble_att_attach(&att, &host, CONN_HANDLE);

    /* Wrong L2CAP channel. */
    l2[0] = 3; l2[1] = 0;
    l2[2] = 0x06; l2[3] = 0x00;
    l2[4] = BLE_ATT_OP_MTU_REQ; l2[5] = 23; l2[6] = 0;
    send_acl_raw(&in, 0, l2, 7);
    check("non-ATT CID rejected", ble_att_poll(&att) == -1);

    /* Empty L2CAP payload: no ATT opcode. */
    peer_ring_init(&in);
    l2[0] = 0; l2[1] = 0;
    l2[2] = 0x04; l2[3] = 0x00;
    send_acl_raw(&in, 0, l2, 4);
    check("empty ATT PDU rejected", ble_att_poll(&att) == -1);

    /* A continuation without a first fragment. */
    peer_ring_init(&in);
    l2[0] = 0xFF; l2[1] = 0xFF;
    send_acl_raw(&in, 1, l2, 2);
    check("orphan continuation rejected", ble_att_poll(&att) == -1);

    /* An HCI event on the shared ring is skipped, then the ATT reply is
     * delivered normally. */
    peer_ring_init(&in);
    {
        static const uint8_t evt[] = { 0x04, 0x0E, 0x04, 0x01, 0x03, 0x0C, 0x00 };
        static const uint8_t rsp[] = { 0x0B, 0x63 };
        peer_send(&in, evt, sizeof(evt));
        send_att(&in, rsp, sizeof(rsp));
    }
    check("event skipped, ATT PDU delivered", ble_att_poll(&att) == 1);
    check("delivered PDU is the read response",
          att.msg.opcode == BLE_ATT_OP_READ_RSP && att.msg.len == 1 &&
          att.msg.data[0] == 0x63);
}

static int drive_gatt(ble_gatt_t *g, cmi_mbox_t *out, cmi_mbox_t *in)
{
    int i;

    for (i = 0; i < 40; i++) {
        int rc = ble_gatt_poll(g);

        if (rc < 0)
            return -1;
        if (rc == 1)
            return 1;
        if (serve_acl(out, in) < 0)
            return -1;
    }
    return 0;
}

static void test_gatt(void)
{
    cmi_mbox_t out;
    cmi_mbox_t in;
    cmi_t host;
    ble_gatt_t g;

    printf("\n4. service and characteristic discovery\n");
    server_mode = 0;
    server_mtu = 247;
    peer_init(&out);
    peer_init(&in);
    cmi_init(&host, &out, &in);
    peer_ring_init(&in);
    out.flags &= (uint16_t)~CMI_FLAG_RESYNC;

    check("start", ble_gatt_start(&g, &host, CONN_HANDLE) == 0);
    check("discovery loop completes", drive_gatt(&g, &out, &in) == 1);
    check("discovery done", ble_gatt_done(&g));
    check("MTU clamped to our maximum", g.att.mtu == BLE_ATT_MTU_MAX);
    check("two services found", g.service_count == 2);
    check("heart rate service",
          g.services[0].start == 0x0001 && g.services[0].end == 0x000B &&
          g.services[0].uuid.uuid16 == 0x180D);
    check("battery service",
          g.services[1].start == 0x0010 && g.services[1].end == 0x0013 &&
          g.services[1].uuid.uuid16 == 0x180F);
    check("three characteristics found", g.char_count == 3);
    check("heart rate measurement declaration",
          g.chars[0].decl_handle == 0x0002 &&
          g.chars[0].value_handle == 0x0003 &&
          g.chars[0].properties == 0x10 &&
          g.chars[0].uuid.uuid16 == 0x2A37 &&
          g.chars[0].service == 0);
    check("body sensor location declaration",
          g.chars[1].decl_handle == 0x0004 &&
          g.chars[1].value_handle == 0x0005 &&
          g.chars[1].properties == 0x02 &&
          g.chars[1].uuid.uuid16 == 0x2A38);
    check("battery level declaration",
          g.chars[2].decl_handle == 0x0011 &&
          g.chars[2].value_handle == 0x0012 &&
          g.chars[2].properties == 0x12 &&
          g.chars[2].uuid.uuid16 == 0x2A19 &&
          g.chars[2].service == 1);

    printf("\n5. reads and writes\n");
    check("read request accepted", ble_att_read(&g.att, 0x0005) == 0);
    check("peer read the request",
          serve_acl(&out, &in) == BLE_ATT_OP_READ_REQ);
    check("read request was 0x0005", get16(last_att_pdu) == 0x0005);
    check("read response poll", ble_att_poll(&g.att) == 1);
    check("read response bytes", g.att.msg.opcode == BLE_ATT_OP_READ_RSP &&
          g.att.msg.len == 3 &&
          memcmp(g.att.msg.data, "HRV", 3) == 0);

    {
        static const uint8_t v[] = { 0x01, 0x00 };
        check("write accepted", ble_att_write(&g.att, 0x0006, v, sizeof(v)) == 0);
    }
    check("peer read the write",
          serve_acl(&out, &in) == BLE_ATT_OP_WRITE_REQ);
    check("write request was 0x0006", get16(last_att_pdu) == 0x0006);
    check("write response poll", ble_att_poll(&g.att) == 1);
    check("write response opcode",
          g.att.msg.opcode == BLE_ATT_OP_WRITE_RSP);

    printf("\n6. error responses and notifications\n");
    check("bad read accepted", ble_att_read(&g.att, 0xFFFF) == 0);
    check("peer read the request",
          serve_acl(&out, &in) == BLE_ATT_OP_READ_REQ);
    check("error poll", ble_att_poll(&g.att) == 1);
    check("error opcode", g.att.msg.opcode == BLE_ATT_OP_ERROR_RSP);
    check("error request handle", get16(g.att.msg.data + 1) == 0xFFFF);
    check("error code", ble_att_error_code(&g.att.msg) ==
          BLE_ATT_ERR_INVALID_HANDLE);

    {
        static const uint8_t ntf[] = {
            BLE_ATT_OP_NOTIFY, 0x04, 0x00, 0x2A
        };
        send_att(&in, ntf, sizeof(ntf));
    }
    check("notification poll", ble_att_poll(&g.att) == 1);
    check("notification opcode", g.att.msg.opcode == BLE_ATT_OP_NOTIFY);
    check("notification handle", get16(g.att.msg.data) == 0x0004);
    check("notification value", g.att.msg.data[2] == 0x2A);

    printf("\n7. find information\n");
    check("find information accepted",
          ble_att_find_info(&g.att, 0x0001, 0x00FF) == 0);
    check("peer read the request",
          serve_acl(&out, &in) == BLE_ATT_OP_FIND_INFO_REQ);
    check("find information poll", ble_att_poll(&g.att) == 1);
    check("find information response",
          g.att.msg.opcode == BLE_ATT_OP_FIND_INFO_RSP &&
          g.att.msg.data[0] == 0x01 && g.att.msg.len == 5);
    check("find information entry", get16(g.att.msg.data + 1) == 0x0002 &&
          get16(g.att.msg.data + 3) == 0x2800);
}

static void test_mtu_fallback(void)
{
    cmi_mbox_t out;
    cmi_mbox_t in;
    cmi_t host;
    ble_gatt_t g;

    printf("\n8. MTU rejection keeps the default\n");
    server_mode = 2;
    server_mtu = 247;
    peer_init(&out);
    peer_init(&in);
    cmi_init(&host, &out, &in);
    peer_ring_init(&in);
    out.flags &= (uint16_t)~CMI_FLAG_RESYNC;

    check("start", ble_gatt_start(&g, &host, CONN_HANDLE) == 0);
    check("discovery still completes", drive_gatt(&g, &out, &in) == 1);
    check("MTU stayed at 23", g.att.mtu == BLE_ATT_MTU_DEFAULT);
    check("services still found", g.service_count == 2);
}

static void test_pagination(void)
{
    cmi_mbox_t out;
    cmi_mbox_t in;
    cmi_t host;
    ble_gatt_t g;

    printf("\n9. service discovery continues after a full response\n");
    server_mode = 1;
    server_mtu = 27;
    peer_init(&out);
    peer_init(&in);
    cmi_init(&host, &out, &in);
    peer_ring_init(&in);
    out.flags &= (uint16_t)~CMI_FLAG_RESYNC;

    check("start", ble_gatt_start(&g, &host, CONN_HANDLE) == 0);
    check("discovery completes", drive_gatt(&g, &out, &in) == 1);
    check("MTU 27 negotiated", g.att.mtu == 27);
    check("five services across two responses", g.service_count == 5);
    check("last service from the second response",
          g.services[4].start == 0x0009 && g.services[4].end == 0x000A &&
          g.services[4].uuid.uuid16 == 0x1813);
    check("no characteristics in this profile", g.char_count == 0);
    check("done", ble_gatt_done(&g));
}

static void test_indication(void)
{
    cmi_mbox_t out;
    cmi_mbox_t in;
    cmi_t host;
    ble_gatt_t g;

    printf("\n10. indication during discovery is confirmed\n");
    server_mode = 3;
    server_mtu = 247;
    confirmations = 0;
    peer_init(&out);
    peer_init(&in);
    cmi_init(&host, &out, &in);
    peer_ring_init(&in);
    out.flags &= (uint16_t)~CMI_FLAG_RESYNC;

    check("start", ble_gatt_start(&g, &host, CONN_HANDLE) == 0);
    check("discovery survives the indication",
          drive_gatt(&g, &out, &in) == 1);
    check("one confirmation sent", confirmations == 1);
    check("services still discovered", g.service_count == 2 &&
          ble_gatt_done(&g));
}

int main(void)
{
    printf("ATT/GATT client test\n");
    test_framing();
    test_reassembly();
    test_errors();
    test_gatt();
    test_mtu_fallback();
    test_pagination();
    test_indication();
    printf("\n%d checks, %d failure(s)\n", checks, failures);
    return failures ? 1 : 0;
}
