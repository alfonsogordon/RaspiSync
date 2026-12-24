#include <stdio.h>
#include "pico/stdlib.h"
#include "hardware/flash.h"

int main(void) {
    stdio_init_all();
    gpio_init(25);
    gpio_set_dir(25, GPIO_OUT);
    const uint8_t commands[] = {0x9f, 0x05, 0x35, 0x15};
    uint8_t results[4][4] = {0};
    for (int i=0;i<4;i++) {
        uint8_t tx[4] = {commands[i],0,0,0};
        flash_do_cmd(tx, results[i], sizeof(tx));
    }
    while (true) {
        gpio_put(25, 1);
        sleep_ms(250);
        gpio_put(25, 0);
        printf("RaspiSync RAM diagnostic\n");
        for (int i=0;i<4;i++)
            printf("CMD %02X: %02X %02X %02X\n", commands[i], results[i][1], results[i][2], results[i][3]);
        sleep_ms(750);
    }
}
