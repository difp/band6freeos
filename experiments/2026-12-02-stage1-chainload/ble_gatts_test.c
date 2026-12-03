/*
 * Host test for the MIT GATT server.
 *
 * A simulated central writes ATT PDUs as H:4 ACL packets into ble_gatts_rx()
 * and inspects the responses the server writes to the C2S ring.  Covered:
 * handle layout, MTU exchange, all discovery requests, reads (including a
 * long value through Read Blob), writes with and without response, CCCD
 * subscriptions, notifications, indications, fragmented ACL input and the
 * error responses for invalid handles and unsupported requests.
 *
 * Nothing here touches the band.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_gatts.h"
#include "cmac_cmi.h"

#include <stdio.h>
#include <string.h>

#define CONN_HANDLE 0x0040u

static int failures;
static int checks;

static cmi_mbox_t c2s;
static cmi_mbox_t s2c;
static cmi_t cmi;
static ble_gatts_t g;

static uint8_t rsp[BLE_GATTS_MAX_PDU];
static uint16_t rsp_len;
static int have_rsp;

static int fw_reads;
static int writes;
static uint16_t last_write_len;
static uint8_t last_write[64];

/* ---- application values ------------------------------------------------- */

static uint8_t device_name[] = "Mi Band 6 OS";
static uint8_t appearance[2] = { 0xC1, 0x00 };
static uint8_t manufacturer[] = "OpenBand";
static uint8_t model[] = "Mi Band 6";
static uint8_t control[64];
static uint8_t telemetry[] = "idle";
static uint8_t vendor_value[] = "v0";

static const uint8_t uuid_gap[2]    = { 0x00, 0x18 };
static const uint8_t uuid_dis[2]    = { 0x0A, 0x18 };
static const uint8_t uuid_ctrl[2]   = { 0x34, 0x12 };
static const uint8_t uuid_name[2]   = { 0x00, 0x2A };
static const uint8_t uuid_app[2]    = { 0x01, 0x2A };
static const uint8_t uuid_man[2]    = { 0x29, 0x2A };
static const uint8_t uuid_model[2]  = { 0x24, 0x2A };
static const uint8_t uuid_fw[2]     = { 0x26, 0x2A };
static const uint8_t uuid_ctl[2]    = { 0x01, 0x40 };
static const uint8_t uuid_tel[2]    = { 0x02, 0x40 };

/* A 128-bit service and characteristic to exercise the long-UUID paths. */
static const uint8_t uuid_vsvc[16] = {
    0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88,
    0x99, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0x00, 0x01
};
static const uint8_t uuid_vchar[16] = {
    0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88,
    0x99, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0x00, 0x02
};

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

static int fw_read(void *ctx, uint16_t handle, uint8_t *dst, uint16_t max,
                   uint16_t *len)
{
    static const char fw[] = "1.0.0-test";

    (void)ctx;
    (void)handle;
    if (max < sizeof(fw) - 1u)
        return -1;
    memcpy(dst, fw, sizeof(fw) - 1u);
    *len = (uint16_t)(sizeof(fw) - 1u);
    fw_reads++;
    return 0;
}

static int control_write(void *ctx, uint16_t handle, const uint8_t *src,
                         uint16_t len)
{
    (void)ctx;
    (void)handle;
    if (len > sizeof(last_write))
        return BLE_ATT_ERR_INVALID_VALUE_LENGTH;
    if (len != 0)
        memcpy(last_write, src, len);
    last_write_len = len;
    writes++;
    return 0;
}

static const ble_gatts_char_def_t gap_chars[] = {
    { uuid_name, 2, BLE_GATT_PROP_READ, device_name,
      (uint16_t)(sizeof(device_name) - 1u), 0, 0, NULL, NULL, NULL },
    { uuid_app, 2, BLE_GATT_PROP_READ, appearance, 2, 0, 0, NULL, NULL, NULL }
};

static const ble_gatts_char_def_t dis_chars[] = {
    { uuid_man, 2, BLE_GATT_PROP_READ, manufacturer,
      (uint16_t)(sizeof(manufacturer) - 1u), 0, 0, NULL, NULL, NULL },
    { uuid_model, 2, BLE_GATT_PROP_READ, model,
      (uint16_t)(sizeof(model) - 1u), 0, 0, NULL, NULL, NULL },
    { uuid_fw, 2, BLE_GATT_PROP_READ, NULL, 0, 0, 0, NULL, fw_read, NULL }
};

static const ble_gatts_char_def_t custom_chars[] = {
    { uuid_ctl, 2, BLE_GATT_PROP_READ | BLE_GATT_PROP_WRITE, control, 0,
      sizeof(control), 0, NULL, NULL, control_write },
    { uuid_tel, 2, BLE_GATT_PROP_READ | BLE_GATT_PROP_NOTIFY |
                   BLE_GATT_PROP_INDICATE, telemetry,
      (uint16_t)(sizeof(telemetry) - 1u), 0, 1, NULL, NULL, NULL }
};

static const ble_gatts_char_def_t vendor_chars[] = {
    { uuid_vchar, 16, BLE_GATT_PROP_READ | BLE_GATT_PROP_WRITE,
      vendor_value, 2, sizeof(vendor_value), 0, NULL, NULL, NULL }
};

static const ble_gatts_service_def_t services[] = {
    { uuid_gap, 2, gap_chars, 2 },
    { uuid_dis, 2, dis_chars, 3 },
    { uuid_ctrl, 2, custom_chars, 2 },
    { uuid_vsvc, 16, vendor_chars, 1 }
};

/* ---- peer plumbing ------------------------------------------------------ */

static void peer_init(cmi_mbox_t *m)
{
    memset(m, 0, sizeof(*m));
    m->magic = CMI_MBOX_MAGIC;
}

static uint16_t ring_avail(const cmi_mbox_t *m)
{
    if (m->wr >= m->rd)
        return (uint16_t)(m->wr - m->rd);
    return (uint16_t)(CMI_MBOX_DATA - m->rd + m->wr);
}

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

static void begin(void)
{
    peer_init(&c2s);
    peer_init(&s2c);
    cmi_init(&cmi, &c2s, &s2c);
    /* This side owns the C2S ring: no peer resync is pending. */
    c2s.flags &= (uint16_t)~CMI_FLAG_RESYNC;
    c2s.rd = 0;
    c2s.wr = 0;
    ble_gatts_attach(&g, &cmi, CONN_HANDLE);
    fw_reads = 0;
    writes = 0;
    last_write_len = 0;
    memset(last_write, 0, sizeof(last_write));
    have_rsp = 0;
    rsp_len = 0;
}

static void send_acl(uint8_t pb, uint16_t handle, const uint8_t *bytes,
                     uint16_t len)
{
    uint8_t pkt[5u + 4u + BLE_GATTS_MAX_PDU];
    uint16_t word = (uint16_t)(handle | ((uint16_t)pb << 12));

    pkt[0] = CMI_H4_ACL;
    put16(pkt + 1, word);
    put16(pkt + 3, len);
    memcpy(pkt + 5, bytes, len);
    (void)ble_gatts_rx(&g, pkt, (uint16_t)(5u + len));
}

static void feed(const uint8_t *pdu, uint16_t len)
{
    uint8_t l2[4u + BLE_GATTS_MAX_PDU];

    put16(l2, len);
    put16(l2 + 2, BLE_ATT_CID);
    memcpy(l2 + 4, pdu, len);
    send_acl(0, CONN_HANDLE, l2, (uint16_t)(4u + len));
}

/* Take the next ATT response, if any.  Returns 1 and fills rsp/rsp_len. */
static int take(void)
{
    uint8_t frame[CMI_FRAME_HDR + 4u + BLE_GATTS_MAX_PDU];
    uint16_t total = 0;

    if (!take_frame(&c2s, frame, sizeof(frame), &total))
        return 0;
    if (total < CMI_FRAME_HDR + 5u)
        return -1;
    if (frame[0] != CMI_TYPE_MSG || get16(frame + 1) != CMI_CLASS_ACL ||
        get16(frame + 3) != 0 || get16(frame + 5) != CONN_HANDLE)
        return -1;
    if (get16(frame + 9) + 4u != (uint16_t)(total - CMI_FRAME_HDR))
        return -1;
    if (get16(frame + 11) != BLE_ATT_CID)
        return -1;
    rsp_len = (uint16_t)(total - CMI_FRAME_HDR - 4u);
    memcpy(rsp, frame + CMI_FRAME_HDR + 4u, rsp_len);
    have_rsp = 1;
    return 1;
}

static void expect_no_response(const char *what)
{
    check(what, take() == 0);
}

static void expect_error(uint8_t req, uint16_t handle, uint8_t err,
                         const char *what)
{
    int got = take();
    int ok = got == 1 && rsp[0] == BLE_ATT_OP_ERROR_RSP && rsp_len == 5 &&
             rsp[1] == req && get16(rsp + 2) == handle && rsp[4] == err;

    check(what, ok);
}

/* ---- tests -------------------------------------------------------------- */

static void test_layout(void)
{
    printf("\n1. attribute table layout\n");
    begin();
    check("init accepted", g.count == 21);
    check("handles are sequential from 1",
          g.attrs[0].handle == 1 && g.attrs[20].handle == 21);
    check("GAP device name value handle",
          ble_gatts_char_handle(&g, 0, 0) == 3);
    check("GAP appearance value handle",
          ble_gatts_char_handle(&g, 0, 1) == 5);
    check("DIS firmware value handle",
          ble_gatts_char_handle(&g, 1, 2) == 12);
    check("custom control value handle",
          ble_gatts_char_handle(&g, 2, 0) == 15);
    check("custom telemetry value handle",
          ble_gatts_char_handle(&g, 2, 1) == 17);
    check("128-bit value handle", ble_gatts_char_handle(&g, 3, 0) == 21);
    check("telemetry CCCD handle is 18",
          ble_gatts_attr_at(&g, 18) != NULL);
    check("device name UUID", ble_gatts_attr_at(&g, 3)->uuid_len == 2 &&
          get16(ble_gatts_attr_at(&g, 3)->uuid) == 0x2A00);
    check("unknown handle has no attribute",
          ble_gatts_attr_at(&g, 0x00FF) == NULL);
}

static void test_mtu(void)
{
    static const uint8_t req64[] = { BLE_ATT_OP_MTU_REQ, 0x40, 0x00 };
    static const uint8_t req512[] = { BLE_ATT_OP_MTU_REQ, 0x00, 0x02 };

    printf("\n2. Exchange MTU\n");
    begin();
    feed(req64, sizeof(req64));
    check("MTU response accepted", take() == 1);
    check("server echoes 64", rsp[0] == BLE_ATT_OP_MTU_RSP &&
          get16(rsp + 1) == 64);
    check("server MTU is 64", g.mtu == 64);

    feed(req512, sizeof(req512));
    check("large MTU response accepted", take() == 1);
    check("server clamps to 185", get16(rsp + 1) == BLE_GATTS_MTU_MAX);
    check("server MTU is 185", g.mtu == 185);
}

static void test_find_info(void)
{
    static const uint8_t req[] = { BLE_ATT_OP_FIND_INFO_REQ,
                                   0x01, 0x00, 0x05, 0x00 };
    static const uint8_t req128[] = { BLE_ATT_OP_FIND_INFO_REQ,
                                      0x15, 0x00, 0x15, 0x00 };

    printf("\n3. Find Information\n");
    begin();
    feed(req, sizeof(req));
    check("find info accepted", take() == 1);
    check("16-bit format", rsp[0] == BLE_ATT_OP_FIND_INFO_RSP && rsp[1] == 1);
    check("five entries", rsp_len == 2u + 5u * 4u);
    check("first entry is the GAP service", get16(rsp + 2) == 1 &&
          get16(rsp + 4) == 0x2800);
    check("last entry is appearance", get16(rsp + 18) == 5 &&
          get16(rsp + 20) == 0x2A01);

    begin();
    feed((const uint8_t[]){ BLE_ATT_OP_MTU_REQ, 0xB9, 0x00 }, 3);
    (void)take();
    feed(req128, sizeof(req128));
    check("128-bit find info accepted", take() == 1);
    check("128-bit format", rsp[1] == 2);
    check("one long-UUID entry", rsp_len == 2u + 18u);
    check("vendor characteristic UUID", get16(rsp + 2) == 21 &&
          memcmp(rsp + 4, uuid_vchar, 16) == 0);
}

static void test_read_by_group(void)
{
    static const uint8_t req[] = { BLE_ATT_OP_READ_BY_GROUP_REQ,
                                   0x01, 0x00, 0xFF, 0xFF, 0x00, 0x28 };
    static const uint8_t req128[] = { BLE_ATT_OP_READ_BY_GROUP_REQ,
                                      0x13, 0x00, 0xFF, 0xFF, 0x00, 0x28 };
    static const uint8_t inc[] = { BLE_ATT_OP_READ_BY_GROUP_REQ,
                                   0x01, 0x00, 0xFF, 0xFF, 0x01, 0x28 };

    printf("\n4. Read By Group Type\n");
    begin();
    feed(req, sizeof(req));
    check("service list accepted", take() == 1);
    check("entry length 6", rsp[0] == BLE_ATT_OP_READ_BY_GROUP_RSP &&
          rsp[1] == 6);
    check("three 16-bit services", rsp_len == 2u + 3u * 6u);
    check("GAP range 1..5", get16(rsp + 2) == 1 && get16(rsp + 4) == 5);
    check("DIS range 6..12", get16(rsp + 8) == 6 && get16(rsp + 10) == 12);
    check("custom range 13..18", get16(rsp + 14) == 13 &&
          get16(rsp + 16) == 18);

    feed(req128, sizeof(req128));
    check("128-bit service accepted", take() == 1);
    check("entry length 20", rsp[1] == 20);
    check("vendor range 19..21", get16(rsp + 2) == 19 &&
          get16(rsp + 4) == 21);
    check("vendor UUID in response", memcmp(rsp + 6, uuid_vsvc, 16) == 0);

    begin();
    feed(inc, sizeof(inc));
    expect_error(BLE_ATT_OP_READ_BY_GROUP_REQ, 1,
                 BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND,
                 "included-service request rejected");
}

static void test_read_by_type(void)
{
    static const uint8_t chars[] = { BLE_ATT_OP_READ_BY_TYPE_REQ,
                                     0x01, 0x00, 0x05, 0x00, 0x03, 0x28 };
    static const uint8_t vchar[] = { BLE_ATT_OP_READ_BY_TYPE_REQ,
                                     0x13, 0x00, 0x15, 0x00,
                                     0x11, 0x22, 0x33, 0x44, 0x55, 0x66,
                                     0x77, 0x88, 0x99, 0xAA, 0xBB, 0xCC,
                                     0xDD, 0xEE, 0x00, 0x02 };

    printf("\n5. Read By Type\n");
    begin();
    feed(chars, sizeof(chars));
    check("characteristic list accepted", take() == 1);
    check("entry length 7", rsp[0] == BLE_ATT_OP_READ_BY_TYPE_RSP &&
          rsp[1] == 7);
    check("two characteristics", rsp_len == 2u + 2u * 7u);
    check("device name declaration", get16(rsp + 2) == 2 && rsp[4] == 0x02 &&
          get16(rsp + 5) == 3 && get16(rsp + 7) == 0x2A00);
    check("appearance declaration", get16(rsp + 9) == 4 &&
          get16(rsp + 12) == 5 && get16(rsp + 14) == 0x2A01);

    begin();
    feed(vchar, sizeof(vchar));
    check("128-bit value read accepted", take() == 1);
    check("value entry length", rsp[1] == 4);
    check("vendor value handle", get16(rsp + 2) == 21);
    check("vendor value bytes", memcmp(rsp + 4, "v0", 2) == 0);
}

static void test_reads(void)
{
    static const uint8_t name[] = { BLE_ATT_OP_READ_REQ, 0x03, 0x00 };
    static const uint8_t app[] = { BLE_ATT_OP_READ_REQ, 0x05, 0x00 };
    static const uint8_t fw[] = { BLE_ATT_OP_READ_REQ, 0x0C, 0x00 };

    printf("\n6. reads\n");
    begin();
    feed(name, sizeof(name));
    check("device name read", take() == 1 &&
          rsp[0] == BLE_ATT_OP_READ_RSP &&
          rsp_len == 1u + sizeof(device_name) - 1u &&
          memcmp(rsp + 1, device_name, sizeof(device_name) - 1u) == 0);
    feed(app, sizeof(app));
    check("appearance read", take() == 1 && rsp_len == 3 &&
          rsp[1] == 0xC1 && rsp[2] == 0x00);
    feed(fw, sizeof(fw));
    check("callback-backed firmware read", take() == 1 &&
          rsp_len == 1u + 10u && memcmp(rsp + 1, "1.0.0-test", 10) == 0);
    check("read callback invoked once", fw_reads == 1);
}

static void test_writes(void)
{
    static const uint8_t wr[] = { BLE_ATT_OP_WRITE_REQ, 0x0F, 0x00,
                                  'h', 'e', 'l', 'l', 'o' };
    static const uint8_t rd[] = { BLE_ATT_OP_READ_REQ, 0x0F, 0x00 };
    static const uint8_t wcmd[] = { 0x52, 0x0F, 0x00, 'c', 'm', 'd' };

    printf("\n7. Characteristic writes\n");
    begin();
    feed(wr, sizeof(wr));
    check("write response", take() == 1 && rsp[0] == BLE_ATT_OP_WRITE_RSP);
    check("write callback saw 5 bytes", writes == 1 && last_write_len == 5 &&
          memcmp(last_write, "hello", 5) == 0);

    feed(rd, sizeof(rd));
    check("value reads back", take() == 1 && rsp_len == 6 &&
          memcmp(rsp + 1, "hello", 5) == 0);

    feed(wcmd, sizeof(wcmd));
    expect_no_response("write command has no response");
    check("write command reached the callback", writes == 2 &&
          last_write_len == 3 && memcmp(last_write, "cmd", 3) == 0);
}

static void test_notifications(void)
{
    static const uint8_t sub[] = { BLE_ATT_OP_WRITE_REQ, 0x12, 0x00,
                                   0x01, 0x00 };
    static const uint8_t unsub[] = { BLE_ATT_OP_WRITE_REQ, 0x12, 0x00,
                                     0x00, 0x00 };
    static const uint8_t subs[] = { BLE_ATT_OP_READ_REQ, 0x12, 0x00 };

    printf("\n8. CCCD subscriptions and notifications\n");
    begin();
    feed(sub, sizeof(sub));
    check("CCCD write response", take() == 1 &&
          rsp[0] == BLE_ATT_OP_WRITE_RSP);
    feed(subs, sizeof(subs));
    check("CCCD reads back 1", take() == 1 && rsp_len == 3 &&
          rsp[1] == 0x01 && rsp[2] == 0x00);

    check("notification sent", ble_gatts_notify(&g, 17, (const uint8_t *)"tick",
                                               4) == 0);
    check("notification frame", take() == 1 &&
          rsp[0] == BLE_ATT_OP_NOTIFY && get16(rsp + 1) == 17 &&
          rsp_len == 7 && memcmp(rsp + 3, "tick", 4) == 0);
    check("notification counter", g.notifications == 1);

    feed(unsub, sizeof(unsub));
    (void)take();
    check("unsubscribed notification refused",
          ble_gatts_notify(&g, 17, (const uint8_t *)"x", 1) == -1);
    check("read-only attribute cannot be notified",
          ble_gatts_notify(&g, 3, (const uint8_t *)"x", 1) == -1);
}

static void test_indication(void)
{
    static const uint8_t sub[] = { BLE_ATT_OP_WRITE_REQ, 0x12, 0x00,
                                   0x03, 0x00 };
    static const uint8_t conf[] = { BLE_ATT_OP_CONFIRM };

    printf("\n9. Indications\n");
    begin();
    feed(sub, sizeof(sub));
    (void)take();
    check("indication sent", ble_gatts_indicate(&g, 17,
          (const uint8_t *)"hi", 2) == 0);
    check("indication frame", take() == 1 &&
          rsp[0] == BLE_ATT_OP_INDICATE && get16(rsp + 1) == 17 &&
          memcmp(rsp + 3, "hi", 2) == 0);
    check("confirmation pending", ble_gatts_confirm_pending(&g) == 1);
    check("second indication refused while pending",
          ble_gatts_indicate(&g, 17, (const uint8_t *)"no", 2) == -1);
    feed(conf, sizeof(conf));
    expect_no_response("confirmation has no response");
    check("confirmation clears pending", ble_gatts_confirm_pending(&g) == 0);
    check("next indication accepted", ble_gatts_indicate(&g, 17,
          (const uint8_t *)"ok", 2) == 0);
    (void)take();
}

static void test_errors(void)
{
    static const uint8_t bad_read[] = { BLE_ATT_OP_READ_REQ, 0xFF, 0x00 };
    static const uint8_t bad_write[] = { BLE_ATT_OP_WRITE_REQ, 0x03, 0x00,
                                         'x' };
    static const uint8_t prepare[] = { 0x16, 0x0F, 0x00, 0x00, 0x00, 'x' };
    static const uint8_t unknown[] = { 0x14, 0x01, 0x00 };
    static const uint8_t short_read[] = { BLE_ATT_OP_READ_REQ };

    printf("\n10. error responses\n");
    begin();
    feed(bad_read, sizeof(bad_read));
    expect_error(BLE_ATT_OP_READ_REQ, 0x00FF, BLE_ATT_ERR_INVALID_HANDLE,
                 "invalid read handle");
    feed(bad_write, sizeof(bad_write));
    expect_error(BLE_ATT_OP_WRITE_REQ, 3, BLE_ATT_ERR_WRITE_NOT_ALLOWED,
                 "write to a read-only value");
    feed(prepare, sizeof(prepare));
    expect_error(0x16, 0, BLE_ATT_ERR_REQUEST_NOT_SUPPORTED,
                 "prepare write is not supported");
    feed(unknown, sizeof(unknown));
    expect_error(0x14, 0, BLE_ATT_ERR_REQUEST_NOT_SUPPORTED,
                 "unknown request is rejected");
    feed(short_read, sizeof(short_read));
    expect_error(BLE_ATT_OP_READ_REQ, 0, BLE_ATT_ERR_INVALID_HANDLE,
                 "short read is rejected");
}

static void test_blob(void)
{
    uint8_t wr[3u + 40];
    static const uint8_t rd[] = { BLE_ATT_OP_READ_REQ, 0x0F, 0x00 };
    static const uint8_t blob[] = { 0x0C, 0x0F, 0x00, 21, 0 };
    static const uint8_t past[] = { 0x0C, 0x0F, 0x00, 50, 0 };

    printf("\n11. long values and Read Blob\n");
    begin();
    wr[0] = BLE_ATT_OP_WRITE_REQ;
    wr[1] = 0x0F;
    wr[2] = 0x00;
    for (unsigned i = 0; i < 40; i++)
        wr[3 + i] = (uint8_t)('a' + (i % 26));
    feed(wr, sizeof(wr));
    check("40-byte write accepted", take() == 1 &&
          rsp[0] == BLE_ATT_OP_WRITE_RSP);

    feed(rd, sizeof(rd));
    check("read is clamped to MTU-2", take() == 1 && rsp_len == 22);
    check("first 21 bytes", memcmp(rsp + 1, wr + 3, 21) == 0);

    feed(blob, sizeof(blob));
    check("blob response", take() == 1 && rsp[0] == BLE_ATT_OP_READ_RSP &&
          rsp_len == 1u + 19u && memcmp(rsp + 1, wr + 3 + 21, 19) == 0);

    feed(past, sizeof(past));
    expect_error(0x0C, 0x0F, BLE_ATT_ERR_INVALID_OFFSET,
                 "offset past the value is rejected");
}

static void test_find_by_type(void)
{
    static const uint8_t req[] = { 0x06, 0x01, 0x00, 0xFF, 0xFF,
                                   0x00, 0x28, 0x0A, 0x18 };
    static const uint8_t missing[] = { 0x06, 0x01, 0x00, 0xFF, 0xFF,
                                       0x00, 0x28, 0x78, 0x56 };

    printf("\n12. Find By Type Value\n");
    begin();
    feed(req, sizeof(req));
    check("service-by-UUID accepted", take() == 1 && rsp[0] == 0x07);
    check("DIS group returned", rsp_len == 7 && get16(rsp + 1) == 6 &&
          get16(rsp + 3) == 12 && get16(rsp + 5) == 0x180A);
    feed(missing, sizeof(missing));
    expect_error(0x06, 1, BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND,
                 "unknown service UUID");
}

static void test_fragments(void)
{
    uint8_t pdu[3u + 20];
    uint8_t l2[4u + 3u + 20];
    static const uint8_t rd[] = { BLE_ATT_OP_READ_REQ, 0x0F, 0x00 };

    printf("\n13. fragmented ACL input\n");
    begin();
    pdu[0] = BLE_ATT_OP_WRITE_REQ;
    pdu[1] = 0x0F;
    pdu[2] = 0x00;
    for (unsigned i = 0; i < 20; i++)
        pdu[3 + i] = (uint8_t)('A' + i);
    put16(l2, sizeof(pdu));
    put16(l2 + 2, BLE_ATT_CID);
    memcpy(l2 + 4, pdu, sizeof(pdu));

    send_acl(0, CONN_HANDLE, l2, 12);
    expect_no_response("first fragment produces no response");
    send_acl(1, CONN_HANDLE, l2 + 12, (uint16_t)(sizeof(l2) - 12u));
    check("second fragment completes the write", take() == 1 &&
          rsp[0] == BLE_ATT_OP_WRITE_RSP);

    feed(rd, sizeof(rd));
    check("reassembled value intact", take() == 1 &&
          rsp_len == 21 && memcmp(rsp + 1, pdu + 3, 20) == 0);

    send_acl(0, (uint16_t)(CONN_HANDLE + 1u), l2, sizeof(l2));
    expect_no_response("packet for another connection is ignored");
}

static void test_subscription_reset(void)
{
    static const uint8_t sub[] = { BLE_ATT_OP_WRITE_REQ, 0x12, 0x00,
                                   0x01, 0x00 };

    printf("\n14. connection lifetime\n");
    begin();
    feed(sub, sizeof(sub));
    (void)take();
    check("subscribed before detach", g.attrs[16].subs == 1);
    ble_gatts_detach(&g);
    check("detach clears subscriptions", g.attrs[16].subs == 0);
    check("detach clears connection", g.connected == 0);
    feed(sub, sizeof(sub));
    expect_no_response("requests after detach are ignored");
    ble_gatts_attach(&g, &cmi, 0x0033);
    check("reattach uses the new connection handle", g.conn_handle == 0x0033);
    check("reattach resets MTU", g.mtu == 23);
}

static void test_init_rejects(void)
{
    static const ble_gatts_char_def_t bad_uuid[] = {
        { NULL, 2, BLE_GATT_PROP_READ, NULL, 0, 0, 0, NULL, NULL, NULL }
    };
    static const ble_gatts_char_def_t bad_store[] = {
        { uuid_name, 2, BLE_GATT_PROP_WRITE, NULL, 0, 4, 0, NULL, NULL, NULL }
    };
    static const ble_gatts_service_def_t bad[] = {
        { uuid_gap, 2, bad_uuid, 1 }
    };
    static const ble_gatts_service_def_t bad2[] = {
        { uuid_gap, 2, bad_store, 1 }
    };

    printf("\n15. init validation\n");
    check("NULL uuid rejected", ble_gatts_init(&g, bad, 1) == -1);
    check("missing writable store rejected",
          ble_gatts_init(&g, bad2, 1) == -1);
    check("NULL table with zero services accepted",
          ble_gatts_init(&g, NULL, 0) == 0 && g.count == 0);
    check("restore the working table",
          ble_gatts_init(&g, services, 4) == 0 && g.count == 21);
}

int main(void)
{
    printf("GATT server host tests\n");
    if (ble_gatts_init(&g, services, 4) != 0) {
        printf("init failed\n");
        return 1;
    }

    test_layout();
    test_mtu();
    test_find_info();
    test_read_by_group();
    test_read_by_type();
    test_reads();
    test_writes();
    test_notifications();
    test_indication();
    test_errors();
    test_blob();
    test_find_by_type();
    test_fragments();
    test_subscription_reset();
    test_init_rejects();

    printf("\n%d checks, %d failure(s)\n", checks, failures);
    return failures != 0;
}
