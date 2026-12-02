/* Weak fallbacks for the optional legacy display kit.
 * NativeUfsProbe references these symbols; the B3 build does not link the
 * display archive yet.  A real archive linked later provides strong
 * definitions and wins over these weak ones.
 */
#include <stdint.h>

#define WEAK __attribute__((weak))

WEAK int native_legacy_test_pattern(void) { return 0; }
WEAK void native_legacy_panic_paint(uint32_t color) { (void)color; }
WEAK void native_legacy_progress(unsigned step, unsigned total) { (void)step; (void)total; }
WEAK void native_legacy_heartbeat_cell(void) {}
WEAK void native_legacy_slot_cell(void) {}
WEAK void native_legacy_usb_cell(void) {}
WEAK unsigned native_legacy_clients_dump(char *out, unsigned cap) { (void)out; (void)cap; return 0; }
WEAK unsigned native_legacy_client_stats(uint32_t *a, uint32_t *b, uint32_t *c, uint32_t *d,
                                         uint32_t *e, uint32_t *f, uint32_t *g, uint32_t *h) {
  (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; return 0;
}
WEAK int sheng_gpucc_next(unsigned *index, uint32_t *value) { (void)index; (void)value; return 0; }
WEAK int sheng_gpu_power_step(void) { return 0; }

WEAK volatile uint32_t native_legacy_client_calls;
WEAK volatile uint32_t native_legacy_transfer_calls;
WEAK volatile uint32_t native_legacy_frame_count;
WEAK volatile uint32_t native_legacy_swap_validation_calls;
WEAK volatile uint32_t native_legacy_frame_kind[32];
WEAK volatile uint64_t native_legacy_frame_stats[32][5];

/* Optional A540 / IOGPU / keystore probes referenced by NativeUfsProbe. */
WEAK volatile int native_a540_abi_calls;
WEAK volatile int native_a540_abi_last_method;
WEAK volatile int native_a540_abi_reports;
WEAK char native_a540_abi_report[64];
WEAK volatile uint32_t native_a540_open_count;
WEAK volatile uint32_t native_a540_open_type;
WEAK volatile uint32_t native_a540_sel_count;
WEAK volatile uint32_t native_a540_sel_last;
WEAK int native_iogpu_accel_probe(void) { return 0; }
WEAK void *native_keyevents_allocate(void) { return 0; }

/* The probe archive owns the strong panic flush; when the NativeUfs runtime is
 * linked the probe cannot be linked beside it, so this keeps XNU linking. */
WEAK void native_panic_flush(void) {}
/* A-line diagnostic/GPU hooks referenced by the display archive.  The
 * display-only B-line build does not include the H103 slot writer or the
 * A540 C3 engine, so keep weak no-op definitions for the link. */
WEAK volatile uint32_t native_h103_slot_state;
WEAK void native_log_flush_hook(void) {}
WEAK int sheng_a540_c3_run(void (*record)(uint32_t)) { (void)record; return -1; }
