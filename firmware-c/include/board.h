#ifndef BOARD_H
#define BOARD_H
#include <stdbool.h>
#include <stdint.h>
#include "stm32f7xx_hal.h"

#ifdef __cplusplus
extern "C" {
#endif

#ifndef VCP_BAUD
#define VCP_BAUD 921600U
#endif

#define LED_PORT      GPIOB
#define LED_GREEN     GPIO_PIN_0
#define LED_BLUE      GPIO_PIN_7
#define LED_RED       GPIO_PIN_14
#define BUTTON_PORT   GPIOC
#define BUTTON_PIN    GPIO_PIN_13

extern UART_HandleTypeDef huart3;

void board_init(void);        /* MPU defaults, caches, 216 MHz, GPIO, VCP, DWT */
void board_banner(const char *app);
bool button_is_down(void);
void fatal(const char *what);

#ifdef __cplusplus
}
#endif
#endif
