/*
 * Host test for the MIT BLE firmware-transfer service.
 *
 * A simulated central drives the real GATT server with ATT write/read PDUs
 * and checks the transfer state machine, CRC-32 accounting, chunk bounds,
 * error paths and the status notification.  Nothing here touches the band
 * or any flash: the "storage" sink is a plain RAM buffer.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_dfu.h"
#include "ble_gatts.h"
#include "cmac_cmi.h"

#include <stdio.h>
#include <string.h>

#define CONN_HANDLE 0x0040u

#define SVC_HANDLE  4u
#define CTRL_HANDLE 6u
#define DATA_HANDLE 8u
#define STAT_HANDLE 10u
#define CCCD_HANDLE 11u

static int failures;
static int checks;

static cmi_mbox_t c2s;
static cmi_mbox_t s2c;
static cmi_t cmi;
static ble_gatts_t g;
static ble_dfu_t dfu;
static ble_gatts_service_def_t services[2];

static uint8_t rsp[BLE_GATTS_MAX_PDU];
static uint16_t rsp_len;
static int have_rsp;

static uint8_t stage[4096];
static ble_dfu_ram_t ram = { stage, sizeof(stage) };
static int sink_calls;
static int sink_fail_at;

static uint8_t image[1000];

/* ---- plumbing ----------------------------------------------------------- */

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

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static int ram_sink(void *ctx, uint32_t offset, const uint8_t *data,
                    uint16_t len)
{
    ble_dfu_ram_t *r = ctx;

    sink_calls++;
    if (sink_fail_at != 0 && sink_calls >= sink_fail_at)
        return -1;
    return ble_dfu_ram_sink(r, offset, data, len);
}

static const uint8_t uuid_gap[2] = { 0x00, 0x18 };
static const uint8_t uuid_name[2] = { 0x00, 0x2A };
static uint8_t device_name[] = "Mi Band 6 OS";

static const ble_gatts_char_def_t gap_chars[] = {
    { uuid_name, 2, BLE_GATT_PROP_READ, device_name,
      (uint16_t)(sizeof(device_name) - 1u), 0, 0, NULL, NULL, NULL }
};

static void setup(ble_dfu_sink_t sink, void *ctx, uint32_t capacity,
                  int stores)
{
    memset(&c2s, 0, sizeof(c2s));
    memset(&s2c, 0, sizeof(s2c));
    c2s.magic = CMI_MBOX_MAGIC;
    s2c.magic = CMI_MBOX_MAGIC;
    cmi_init(&cmi, &c2s, &s2c);
    c2s.flags &= (uint16_t)~CMI_FLAG_RESYNC;

    sink_calls = 0;
    sink_fail_at = 0;

    ble_dfu_init(&dfu, sink, ctx, capacity, stores);
    services[0].uuid = uuid_gap;
    services[0].uuid_len = 2;
    services[0].chars = gap_chars;
    services[0].char_count = 1;
    services[1] = *ble_dfu_service(&dfu);

    ble_gatts_init(&g, services, 2);
    ble_gatts_attach(&g, &cmi, CONN_HANDLE);

    have_rsp = 0;
    rsp_len = 0;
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

static void feed(const uint8_t *pdu, uint16_t len)
{
    uint8_t l2[4u + BLE_GATTS_MAX_PDU];
    uint8_t pkt[5u + 4u + BLE_GATTS_MAX_PDU];

    put16(l2, len);
    put16(l2 + 2, BLE_ATT_CID);
    memcpy(l2 + 4, pdu, len);
    pkt[0] = CMI_H4_ACL;
    put16(pkt + 1, CONN_HANDLE);
    put16(pkt + 3, (uint16_t)(4u + len));
    memcpy(pkt + 5, l2, (size_t)(4u + len));
    (void)ble_gatts_rx(&g, pkt, (uint16_t)(5u + 4u + len));
}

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

static void write_req(uint16_t handle, const uint8_t *data, uint16_t len)
{
    uint8_t pdu[3u + BLE_GATTS_MAX_PDU];

    pdu[0] = BLE_ATT_OP_WRITE_REQ;
    put16(pdu + 1, handle);
    if (len != 0)
        memcpy(pdu + 3, data, len);
    feed(pdu, (uint16_t)(3u + len));
}

static void write_cmd(uint16_t handle, const uint8_t *data, uint16_t len)
{
    uint8_t pdu[3u + BLE_GATTS_MAX_PDU];

    pdu[0] = 0x52u;
    put16(pdu + 1, handle);
    if (len != 0)
        memcpy(pdu + 3, data, len);
    feed(pdu, (uint16_t)(3u + len));
}

static int read_req(uint16_t handle)
{
    uint8_t pdu[3];

    pdu[0] = BLE_ATT_OP_READ_REQ;
    put16(pdu + 1, handle);
    feed(pdu, sizeof(pdu));
    return take();
}

static int expect_write_rsp(const char *what)
{
    int got = take();

    check(what, got == 1 && rsp[0] == BLE_ATT_OP_WRITE_RSP && rsp_len == 1);
    return got == 1 && rsp[0] == BLE_ATT_OP_WRITE_RSP;
}

static int get_status(uint8_t *out)
{
    if (read_req(STAT_HANDLE) != 1 || rsp[0] != BLE_ATT_OP_READ_RSP ||
        rsp_len != 1u + BLE_DFU_STATUS_LEN)
        return -1;
    memcpy(out, rsp + 1, BLE_DFU_STATUS_LEN);
    return 0;
}

static void begin(uint32_t total, uint32_t crc)
{
    uint8_t pdu[9];

    pdu[0] = BLE_DFU_OP_BEGIN;
    put32(pdu + 1, total);
    put32(pdu + 5, crc);
    write_req(CTRL_HANDLE, pdu, sizeof(pdu));
    (void)expect_write_rsp("BEGIN answered");
}

static void end_transfer(void)
{
    static const uint8_t pdu[1] = { BLE_DFU_OP_END };

    write_req(CTRL_HANDLE, pdu, 1);
    (void)expect_write_rsp("END answered");
}

static void abort_transfer(void)
{
    static const uint8_t pdu[1] = { BLE_DFU_OP_ABORT };

    write_req(CTRL_HANDLE, pdu, 1);
    (void)expect_write_rsp("ABORT answered");
}

static void make_image(void)
{
    unsigned i;

    for (i = 0; i < sizeof(image); i++)
        image[i] = (uint8_t)(i * 37u + 11u);
}

/* ---- tests -------------------------------------------------------------- */

static void test_crc(void)
{
    static const uint8_t digits[] = "123456789";

    printf("\n1. CRC-32\n");
    check("empty image is 0", ble_dfu_crc32(NULL, 0) == 0u);
    check("standard check vector",
          ble_dfu_crc32(digits, 9) == 0xCBF43926u);
    check("1000-byte fixture",
          ble_dfu_crc32(image, sizeof(image)) == 0xC3905A1Du);
}

static void test_layout(void)
{
    printf("\n2. service layout\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    check("DFU service is the second group", g.count == 11);
    check("service handle", ble_gatts_attr_at(&g, SVC_HANDLE) != NULL &&
          get16(ble_gatts_attr_at(&g, SVC_HANDLE)->decl_uuid) ==
              BLE_DFU_SERVICE_UUID);
    check("control value handle", ble_gatts_char_handle(&g, 1, 0) ==
          CTRL_HANDLE);
    check("data value handle", ble_gatts_char_handle(&g, 1, 1) ==
          DATA_HANDLE);
    check("status value handle", ble_gatts_char_handle(&g, 1, 2) ==
          STAT_HANDLE);
    check("status CCCD follows the status value",
          ble_gatts_attr_at(&g, CCCD_HANDLE) != NULL);
    check("control is write-only",
          (ble_gatts_attr_at(&g, CTRL_HANDLE)->props &
           (BLE_GATT_PROP_WRITE | BLE_GATT_PROP_WRITE_NR)) ==
              BLE_GATT_PROP_WRITE);
    check("data is write-without-response",
          (ble_gatts_attr_at(&g, DATA_HANDLE)->props &
           BLE_GATT_PROP_WRITE_NR) != 0);
}

static void test_full_transfer(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];
    uint32_t crc = ble_dfu_crc32(image, sizeof(image));
    uint16_t off;

    printf("\n3. complete transfer into RAM\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    memset(stage, 0, sizeof(stage));

    begin(sizeof(image), crc);
    check("state is RECEIVING", dfu.state == BLE_DFU_ST_RECEIVING);
    check("BEGIN announced total", dfu.total == sizeof(image));
    check("BEGIN announced CRC", dfu.expected == crc);

    for (off = 0; off < sizeof(image); off = (uint16_t)(off + 100u)) {
        uint16_t n = (uint16_t)(sizeof(image) - off);

        if (n > 100u)
            n = 100u;
        write_cmd(DATA_HANDLE, image + off, n);
    }
    check("all chunks accounted", dfu.offset == sizeof(image));
    check("sink saw every chunk", sink_calls == 10);
    check("RAM copy matches the image",
          memcmp(stage, image, sizeof(image)) == 0);

    check("running CRC matches", get_status(status) == 0 &&
          get32(status + 12) == crc);
    check("offset in status", get32(status + 4) == sizeof(image));

    end_transfer();
    check("state is COMPLETE", dfu.state == BLE_DFU_ST_COMPLETE);
    check("status reports verified + stored",
          get_status(status) == 0 && status[0] == BLE_DFU_ST_COMPLETE &&
          status[1] == BLE_DFU_ERR_NONE &&
          status[2] == (BLE_DFU_FLAG_STORED | BLE_DFU_FLAG_VERIFIED));
    check("CRC in status", get32(status + 12) == crc);
}

static void test_running_crc(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];
    uint32_t crc100 = ble_dfu_crc32(image, 100);

    printf("\n4. incremental CRC\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    begin(1000, ble_dfu_crc32(image, 1000));
    check("empty running CRC is zero", get_status(status) == 0 &&
          get32(status + 12) == 0u);
    write_cmd(DATA_HANDLE, image, 100);
    check("running CRC after 100 bytes", get_status(status) == 0 &&
          get32(status + 12) == crc100);
}

static void test_bad_crc(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n5. CRC mismatch\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    begin(10, 0x12345678u);
    write_cmd(DATA_HANDLE, image, 10);
    end_transfer();
    check("state is ERROR", dfu.state == BLE_DFU_ST_ERROR);
    check("error is CRC", get_status(status) == 0 &&
          status[1] == BLE_DFU_ERR_CRC);
    check("not flagged verified", status[2] == 0);
}

static void test_short(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n6. short image\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    begin(10, ble_dfu_crc32(image, 10));
    write_cmd(DATA_HANDLE, image, 5);
    end_transfer();
    check("state is ERROR", dfu.state == BLE_DFU_ST_ERROR);
    check("error is SHORT", get_status(status) == 0 &&
          status[1] == BLE_DFU_ERR_SHORT);
    check("offset stops at five", dfu.offset == 5);
}

static void test_oversize(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n7. bounds\n");
    setup(ram_sink, &ram, 64, 1);
    begin(65, 0);
    check("total above capacity is rejected",
          dfu.state == BLE_DFU_ST_ERROR &&
          dfu.error == BLE_DFU_ERR_OVERSIZE);
    check("status carries OVERSIZE", get_status(status) == 0 &&
          status[1] == BLE_DFU_ERR_OVERSIZE);

    setup(ram_sink, &ram, 64, 1);
    begin(10, ble_dfu_crc32(image, 10));
    write_cmd(DATA_HANDLE, image, 11);
    check("chunk past total is rejected",
          dfu.state == BLE_DFU_ST_ERROR &&
          dfu.error == BLE_DFU_ERR_OVERSIZE);
    check("sink was never called", sink_calls == 0);
}

static void test_ordering(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n8. ordering and restart\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    write_cmd(DATA_HANDLE, image, 10);
    check("data before BEGIN is dropped", dfu.state == BLE_DFU_ST_IDLE &&
          dfu.dropped == 1);
    check("dropped count in status", get_status(status) == 0 &&
          status[3] == 1);
    check("nothing reached the sink", sink_calls == 0);

    begin(10, ble_dfu_crc32(image + 20, 10));
    write_cmd(DATA_HANDLE, image, 5);
    begin(10, ble_dfu_crc32(image + 20, 10));
    check("restart resets offset", dfu.offset == 0);
    check("restart keeps RECEIVING", dfu.state == BLE_DFU_ST_RECEIVING);
    write_cmd(DATA_HANDLE, image + 20, 10);
    end_transfer();
    check("restarted transfer completes", dfu.state == BLE_DFU_ST_COMPLETE);
    check("stage holds only the second image",
          memcmp(stage, image + 20, 10) == 0);
}

static void test_abort(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n9. abort\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    begin(10, ble_dfu_crc32(image, 10));
    write_cmd(DATA_HANDLE, image, 4);
    abort_transfer();
    check("state is ABORTED", dfu.state == BLE_DFU_ST_ABORTED);
    check("error is clear", get_status(status) == 0 &&
          status[1] == BLE_DFU_ERR_NONE);
    end_transfer();
    check("END after ABORT is a state error",
          dfu.state == BLE_DFU_ST_ERROR && dfu.error == BLE_DFU_ERR_STATE);
}

static void test_sink_failure(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n10. sink failure\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    sink_fail_at = 3;
    begin(100, ble_dfu_crc32(image, 100));
    write_cmd(DATA_HANDLE, image, 10);
    write_cmd(DATA_HANDLE, image + 10, 10);
    write_cmd(DATA_HANDLE, image + 20, 10);
    check("state is ERROR", dfu.state == BLE_DFU_ST_ERROR);
    check("error is SINK", get_status(status) == 0 &&
          status[1] == BLE_DFU_ERR_SINK);
    check("offset did not pass the failed chunk", dfu.offset == 20);
}

static void test_bad_control(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];
    static const uint8_t short_begin[4] = { BLE_DFU_OP_BEGIN, 1, 0, 0 };
    static const uint8_t unknown[1] = { 0x7F };

    printf("\n11. control-point errors\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    write_req(CTRL_HANDLE, short_begin, sizeof(short_begin));
    check("short BEGIN gets an ATT length error",
          take() == 1 && rsp[0] == BLE_ATT_OP_ERROR_RSP && rsp_len == 5 &&
          rsp[4] == BLE_ATT_ERR_INVALID_VALUE_LENGTH);
    check("state is still IDLE", dfu.state == BLE_DFU_ST_IDLE);

    write_req(CTRL_HANDLE, unknown, sizeof(unknown));
    (void)expect_write_rsp("unknown opcode answered");
    check("unknown opcode is reported", dfu.state == BLE_DFU_ST_ERROR &&
          get_status(status) == 0 && status[1] == BLE_DFU_ERR_OPCODE);
}

static void test_discard(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n12. verify-only sink\n");
    setup(ble_dfu_discard_sink, NULL, 100000, 0);
    begin(sizeof(image), ble_dfu_crc32(image, sizeof(image)));
    for (uint16_t off = 0; off < sizeof(image); off = (uint16_t)(off + 100u)) {
        uint16_t n = (uint16_t)(sizeof(image) - off);

        if (n > 100u)
            n = 100u;
        write_cmd(DATA_HANDLE, image + off, n);
    }
    end_transfer();
    check("state is COMPLETE", dfu.state == BLE_DFU_ST_COMPLETE);
    check("verified but not stored", get_status(status) == 0 &&
          status[2] == BLE_DFU_FLAG_VERIFIED);
    check("nothing was stored", dfu.stores == 0);
}

static void test_notification(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];
    uint8_t cccd[2] = { 1, 0 };
    uint32_t crc = ble_dfu_crc32(image, 1000);

    printf("\n13. status notification\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    write_req(CCCD_HANDLE, cccd, 2);
    (void)expect_write_rsp("CCCD subscribe");
    check("status handle resolves", ble_gatts_char_handle(&g, 1, 2) ==
          STAT_HANDLE);
    check("nothing pending initially",
          ble_dfu_notify(&dfu, &g, STAT_HANDLE) == 1);

    begin(1000, crc);
    check("BEGIN sets the pending flag", dfu.status_pending != 0);
    check("notification sent",
          ble_dfu_notify(&dfu, &g, STAT_HANDLE) == 0);
    check("notification is 16 status bytes",
          take() == 1 && rsp[0] == BLE_ATT_OP_NOTIFY &&
          rsp_len == 3u + BLE_DFU_STATUS_LEN &&
          get16(rsp + 1) == STAT_HANDLE);
    memcpy(status, rsp + 3, BLE_DFU_STATUS_LEN);
    check("notification carries RECEIVING", status[0] ==
          BLE_DFU_ST_RECEIVING);
    check("no duplicate notification",
          ble_dfu_notify(&dfu, &g, STAT_HANDLE) == 1);

    setup(ram_sink, &ram, sizeof(stage), 1);
    begin(10, crc);
    check("unsubscribed notify fails", ble_dfu_notify(&dfu, &g,
          STAT_HANDLE) == -1);
}

static void test_large_chunks(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];
    static const uint8_t mtu_req[3] = { BLE_ATT_OP_MTU_REQ, 0xB9, 0x00 };
    uint16_t off = 0;
    int chunks = 0;

    printf("\n14. MTU 185, 181-byte chunks\n");
    setup(ram_sink, &ram, 4096, 1);
    feed(mtu_req, sizeof(mtu_req));
    check("MTU exchanged", take() == 1 && rsp[0] == BLE_ATT_OP_MTU_RSP &&
          get16(rsp + 1) == 185);
    begin(1000, ble_dfu_crc32(image, 1000));
    while (off < 1000) {
        uint16_t n = (uint16_t)(1000 - off);

        if (n > 181u)
            n = 181u;
        write_cmd(DATA_HANDLE, image + off, n);
        off = (uint16_t)(off + n);
        chunks++;
    }
    check("six chunks cover the image", chunks == 6);
    check("offset is exact", dfu.offset == 1000);
    check("RAM copy is exact", memcmp(stage, image, 1000) == 0);
    end_transfer();
    check("transfer completes", dfu.state == BLE_DFU_ST_COMPLETE &&
          get_status(status) == 0 && get32(status + 12) ==
              ble_dfu_crc32(image, 1000));
}

static void test_complete_is_terminal(void)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    printf("\n15. terminal state\n");
    setup(ram_sink, &ram, sizeof(stage), 1);
    begin(10, ble_dfu_crc32(image, 10));
    write_cmd(DATA_HANDLE, image, 10);
    end_transfer();
    check("complete", dfu.state == BLE_DFU_ST_COMPLETE);
    write_cmd(DATA_HANDLE, image, 10);
    check("late data is dropped, state unchanged",
          dfu.state == BLE_DFU_ST_COMPLETE && dfu.dropped == 1 &&
          dfu.offset == 10);
    check("status still verified", get_status(status) == 0 &&
          status[2] == (BLE_DFU_FLAG_STORED | BLE_DFU_FLAG_VERIFIED));
}

int main(void)
{
    make_image();
    printf("BLE DFU host test\n");

    test_crc();
    test_layout();
    test_full_transfer();
    test_running_crc();
    test_bad_crc();
    test_short();
    test_oversize();
    test_ordering();
    test_abort();
    test_sink_failure();
    test_bad_control();
    test_discard();
    test_notification();
    test_large_chunks();
    test_complete_is_terminal();

    printf("\n%d checks, %d failure(s)\n", checks, failures);
    return failures == 0 ? 0 : 1;
}
