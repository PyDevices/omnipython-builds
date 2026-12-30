// SPDX-License-Identifier: MIT

#include <assert.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Host stand-ins for the allocation, queue and hardware APIs used by the
// extracted driver and bus-lock functions. Only two chip selects are exposed.
enum {
    ESP_OK, ESP_ERR_NO_MEM, ESP_ERR_INVALID_ARG, ESP_ERR_INVALID_STATE,
    ESP_ERR_NOT_SUPPORTED, ESP_ERR_NOT_FOUND,
};
enum { DEV_NUM_MAX = 2, HOST = 1 };
enum { FAIL_LOCK = 1, FAIL_SEMAPHORE, FAIL_DRIVER, FAIL_TX_QUEUE, FAIL_RX_QUEUE, FAIL_TIMING };

typedef int esp_err_t;
typedef int spi_host_device_t;
typedef int spi_clock_source_t;
typedef int soc_module_clk_t;
typedef unsigned spi_trans_priv_t;
typedef struct spi_bus_lock_dev_t spi_bus_lock_dev_t, *spi_bus_lock_dev_handle_t;
typedef struct spi_bus_lock_t {
    atomic_intptr_t dev[DEV_NUM_MAX];
    int host_id, periph_cs_num;
    spi_bus_lock_dev_t *acquiring_dev, *last_dev;
    bool acq_dev_bg_active;
} spi_bus_lock_t, *spi_bus_lock_handle_t;
struct spi_bus_lock_dev_t {
    spi_bus_lock_t *parent;
    uint32_t mask;
    void *semphr;
};
typedef struct { int cs_num, host_id; } spi_bus_lock_config_t;
typedef struct { unsigned flags; } spi_bus_lock_dev_config_t;
typedef struct {
    spi_bus_lock_handle_t lock;
    unsigned flags;
    uint64_t gpio_reserve;
} spi_bus_attr_t;
typedef struct {
    int half_duplex, no_compensate, clk_src_hz, expected_freq, duty_cycle, input_delay_ns, use_gpio;
} spi_hal_timing_param_t;
typedef struct {
    int clock_source, source_pre_div, source_real_freq, rx_sample_point, real_freq;
} spi_hal_timing_conf_t;
typedef struct {
    spi_hal_timing_conf_t timing_conf;
    int mode, cs_setup, cs_hold, cs_pin_id, sio, half_duplex, tx_lsbfirst, rx_lsbfirst, no_compensate, positive_cs;
} spi_hal_dev_config_t;
typedef struct {
    void (*post_cb)(void *);
    int clock_source, spics_io_num, clock_speed_hz, duty_cycle_pos, input_delay_ns;
    int sample_point, queue_size, mode, cs_ena_pretrans, cs_ena_posttrans;
    unsigned flags;
} spi_device_interface_config_t;
typedef struct spi_device_t spi_device_t, *spi_device_handle_t;
typedef struct {
    const spi_bus_attr_t *bus_attr;
    spi_device_t *device[DEV_NUM_MAX], *device_acquiring_lock;
    int cur_cs;
    struct { int hw; } hal;
} spi_host_t;
struct spi_device_t {
    int id;
    spi_bus_lock_dev_handle_t dev_lock;
    void *trans_queue, *ret_queue;
    spi_device_interface_config_t cfg;
    spi_host_t *host;
    spi_hal_dev_config_t hal_dev;
};

#define IRAM_ATTR
#define SPI_CHECK(condition, message, error) do { if (!(condition)) { return error; } } while (0)
#define ESP_LOGD(...) ((void)0)
#define ESP_LOGV(...) ((void)0)
#define BUS_LOCK_DEBUG_EXECUTE_CHECK(condition) assert(condition)
#define DEV_MASK(id) (1U << (id))
#define ID_DEV_MASK(mask) (__builtin_ffs(mask) - 1)
#define SPI_BUS_LOCK_DEV_FLAG_CS_REQUIRED 1
#define SPI_CLK_SRC_DEFAULT 1
#define SOC_MOD_CLK_RC_FAST 2
#define SPI_SAMPLING_POINT_PHASE_1 1
#define SPICOMMON_BUSFLAG_IOMUX_PINS 1
#define SPI_DEVICE_NO_RETURN_RESULT (1U << 0)
#define SPI_DEVICE_HALFDUPLEX (1U << 1)
#define SPI_DEVICE_NO_DUMMY (1U << 2)
#define SPI_DEVICE_3WIRE (1U << 3)
#define SPI_DEVICE_TXBIT_LSBFIRST (1U << 4)
#define SPI_DEVICE_RXBIT_LSBFIRST (1U << 5)
#define SPI_DEVICE_POSITIVE_CS (1U << 6)
#define SPI_MASTER_MALLOC_CAPS 0
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define portMAX_DELAY UINT32_MAX
#define PERIPH_RCC_ATOMIC() if (true)
#define GPIO_IS_VALID_OUTPUT_GPIO(pin) ((pin) < 49)

static spi_host_t *bus_driver_ctx[2];
static int fault, fault_reached, queues_created, live_allocations;
static unsigned cs_pins;

static bool inject(int stage) {
    if (fault != stage) {
        return false;
    }
    ++fault_reached;
    assert(bus_driver_ctx[HOST]->device[0]);
    assert(bus_driver_ctx[HOST]->bus_attr->lock->dev[1] != 0 || stage == FAIL_TIMING);
    return true;
}

static void *allocate(size_t size) {
    void *ptr = calloc(1, size);
    assert(ptr);
    ++live_allocations;
    return ptr;
}

static void release(void *ptr) {
    if (ptr != NULL) {
        --live_allocations;
        free(ptr);
    }
}

static void *heap_caps_calloc(size_t n, size_t size, int caps) {
    return (size == sizeof(spi_bus_lock_dev_t) && inject(FAIL_LOCK)) ? NULL : allocate(n * size);
}
static void *heap_caps_malloc(size_t size, int caps) {
    return inject(FAIL_DRIVER) ? NULL : allocate(size);
}
static void *xSemaphoreCreateBinaryWithCaps(int caps) {
    return inject(FAIL_SEMAPHORE) ? NULL : allocate(1);
}
static void *xQueueCreate(int count, size_t item_size) {
    assert(count == 1);
    int stage = (queues_created++ == 0) ? FAIL_TX_QUEUE : FAIL_RX_QUEUE;
    return inject(stage) ? NULL : allocate(item_size);
}
#define vSemaphoreDeleteWithCaps release
#define vQueueDelete release

static int uxQueueMessagesWaiting(void *queue) {
    assert(queue);
    return 0;
}
static void lock_status_init(spi_bus_lock_t *lock) {
    for (int i = 0; i < DEV_NUM_MAX; ++i) {
        atomic_init(&lock->dev[i], 0);
    }
}
static int lock_status_fetch(spi_bus_lock_t *lock) { return 0; }
static bool is_valid_host(int host) { return host == HOST; }
static esp_err_t spi_master_init_driver(int host) { abort(); }
static esp_err_t esp_clk_tree_enable_src(int source, bool enable) { return ESP_OK; }
static void esp_clk_tree_src_get_freq_hz(int source, int precision, uint32_t *hz) { *hz = 40000000; }
#define ESP_CLK_TREE_SRC_FREQ_PRECISION_CACHED 0

static esp_err_t spi_hal_cal_clock_conf(const spi_hal_timing_param_t *param, spi_hal_timing_conf_t *conf) {
    memset(conf, 0, sizeof(*conf));
    return inject(FAIL_TIMING) ? ESP_ERR_NOT_SUPPORTED : ESP_OK;
}
static bool spi_ll_master_is_rx_std_sample_supported(void) { return true; }
static void spi_device_acquire_bus(spi_device_handle_t handle, unsigned ticks) { abort(); }
static void spi_device_release_bus(spi_device_handle_t handle) { abort(); }
static void spi_ll_set_clk_source(int hw, int source) { abort(); }
static void spicommon_cs_initialize(int host, unsigned pin, int slot, bool use_gpio, ...) {
    assert(host == HOST && slot < DEV_NUM_MAX);
    assert(!(cs_pins & (1U << pin)));
    cs_pins |= 1U << pin;
}
static void spicommon_cs_free_io(unsigned pin, ...) {
    assert(cs_pins & (1U << pin));
    cs_pins &= ~(1U << pin);
}

// Exit with a deterministic diagnostic if real ESP-IDF teardown asserts.
#undef assert
#define assert(condition) do { \
    if (!(condition)) { \
        puts("ESP-IDF assertion: " #condition); \
        exit(1); \
    } \
} while (0)
#define free release
#include "idf_spi_functions.h"
#undef free
#undef assert
#include <assert.h>

int main(int argc, char **argv) {
    assert(argc == 3);
    int stage = atoi(argv[1]);
    bool retry = strcmp(argv[2], "retry") == 0;
    spi_bus_lock_handle_t lock = NULL;
    const spi_bus_lock_config_t config = { .host_id = HOST, .cs_num = DEV_NUM_MAX };
    assert(spi_bus_init_lock(&lock, &config) == ESP_OK);
    spi_bus_attr_t attr = { .lock = lock };
    spi_host_t host = { .bus_attr = &attr, .cur_cs = DEV_NUM_MAX };
    bus_driver_ctx[HOST] = &host;

    spi_device_handle_t lcd = NULL, device = NULL;
    spi_device_interface_config_t dev = { .spics_io_num = 4, .clock_speed_hz = 100000, .queue_size = 1 };
    assert(spi_bus_add_device(HOST, &dev, &lcd) == ESP_OK && lcd->id == 0);
    dev.spics_io_num = 5;
    queues_created = 0;
    fault = stage;
    esp_err_t failure = stage == FAIL_TIMING ? ESP_ERR_NOT_SUPPORTED : ESP_ERR_NO_MEM;
    assert(spi_bus_add_device(HOST, &dev, &device) == failure);
    assert(fault_reached == 1 && device == NULL && host.device[0] == lcd && host.device[1] == NULL);
    assert(cs_pins == (1U << 4));
    fault = 0;

    if (retry) {
        esp_err_t err = spi_bus_add_device(HOST, &dev, &device);
        if (err != ESP_OK) {
            assert(err == ESP_ERR_NO_MEM && lock->dev[1] != 0);
            puts("retry failed: chip-select slot 1 stayed reserved");
            return 1;
        }
        assert(device && device->id == 1 && spi_bus_remove_device(device) == ESP_OK);
    }

    assert(spi_bus_remove_device(lcd) == ESP_OK);
    spi_bus_deinit_lock(lock);
    assert(live_allocations == 0 && cs_pins == 0);
    puts(retry ? "retry and teardown passed" : "teardown immediately after failure passed");
    return 0;
}
