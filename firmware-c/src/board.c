#include <stdio.h>
#include "bench.h"
#include "board.h"
#include "git_info.h"

UART_HandleTypeDef huart3;
static bool dwt_ok;
static uint32_t dwt_last, dwt_high;

uint64_t bench_now(void)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    uint32_t now = DWT->CYCCNT;
    if (now < dwt_last) dwt_high++;
    dwt_last = now;
    uint64_t v = ((uint64_t)dwt_high << 32) | now;
    __set_PRIMASK(primask);
    return v;
}

bool bench_init(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->LAR = 0xC5ACCE55;
    DWT->CYCCNT = 0;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    uint32_t a = DWT->CYCCNT;
    __NOP(); __NOP(); __NOP(); __NOP();
    return DWT->CYCCNT != a;
}

void SysTick_Handler(void)
{
    HAL_IncTick();
    (void)bench_now();
}

void fatal(const char *what)
{
    printf("FATAL: %s\r\n", what);
    __HAL_RCC_GPIOB_CLK_ENABLE();
    GPIO_InitTypeDef g = { .Pin = LED_RED, .Mode = GPIO_MODE_OUTPUT_PP };
    HAL_GPIO_Init(LED_PORT, &g);
    HAL_GPIO_WritePin(LED_PORT, LED_RED, GPIO_PIN_SET);
    __disable_irq();
    for (;;) { }
}

/* HSE bypass 8 MHz (ST-LINK MCO) -> VCO 432 MHz -> SYSCLK 216, PLLQ 48 MHz.
 * HCLK 216, APB1 54, APB2 108. */
static bool clock_init(void)
{
    RCC_OscInitTypeDef osc = {0};
    RCC_ClkInitTypeDef clk = {0};
    RCC_PeriphCLKInitTypeDef per = {0};

    __HAL_RCC_PWR_CLK_ENABLE();
    __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

    osc.OscillatorType = RCC_OSCILLATORTYPE_HSE;
    osc.HSEState = RCC_HSE_BYPASS;
    osc.PLL.PLLState = RCC_PLL_ON;
    osc.PLL.PLLSource = RCC_PLLSOURCE_HSE;
    osc.PLL.PLLM = 4;
    osc.PLL.PLLN = 216;
    osc.PLL.PLLP = RCC_PLLP_DIV2;
    osc.PLL.PLLQ = 9;
    osc.PLL.PLLR = 2;
    if (HAL_RCC_OscConfig(&osc) != HAL_OK) return false;
    if (HAL_PWREx_EnableOverDrive() != HAL_OK) return false;

    clk.ClockType = RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_HCLK |
                    RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
    clk.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
    clk.AHBCLKDivider = RCC_SYSCLK_DIV1;
    clk.APB1CLKDivider = RCC_HCLK_DIV4;
    clk.APB2CLKDivider = RCC_HCLK_DIV2;
    if (HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_7) != HAL_OK) return false;

    per.PeriphClockSelection = RCC_PERIPHCLK_CLK48 | RCC_PERIPHCLK_USART3;
    per.Clk48ClockSelection = RCC_CLK48SOURCE_PLL;
    per.Usart3ClockSelection = RCC_USART3CLKSOURCE_PCLK1;
    return HAL_RCCEx_PeriphCLKConfig(&per) == HAL_OK;
}

static void gpio_init(void)
{
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_GPIOC_CLK_ENABLE();
    GPIO_InitTypeDef g = {0};
    g.Pin = LED_GREEN | LED_BLUE | LED_RED;
    g.Mode = GPIO_MODE_OUTPUT_PP;
    HAL_GPIO_Init(LED_PORT, &g);
    g.Pin = BUTTON_PIN;
    g.Mode = GPIO_MODE_INPUT;
    g.Pull = GPIO_NOPULL;           /* board has an external pull-down */
    HAL_GPIO_Init(BUTTON_PORT, &g);
}

static bool vcp_init(void)
{
    __HAL_RCC_GPIOD_CLK_ENABLE();
    __HAL_RCC_USART3_CLK_ENABLE();
    GPIO_InitTypeDef g = {0};
    g.Pin = GPIO_PIN_8 | GPIO_PIN_9;
    g.Mode = GPIO_MODE_AF_PP;
    g.Pull = GPIO_PULLUP;
    g.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
    g.Alternate = GPIO_AF7_USART3;
    HAL_GPIO_Init(GPIOD, &g);

    huart3.Instance = USART3;
    huart3.Init.BaudRate = VCP_BAUD;
    huart3.Init.WordLength = UART_WORDLENGTH_8B;
    huart3.Init.StopBits = UART_STOPBITS_1;
    huart3.Init.Parity = UART_PARITY_NONE;
    huart3.Init.Mode = UART_MODE_TX_RX;
    huart3.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart3.Init.OverSampling = UART_OVERSAMPLING_16;
    return HAL_UART_Init(&huart3) == HAL_OK;
}

void board_init(void)
{
#if ENABLE_ICACHE
    SCB_EnableICache();
#endif
#if ENABLE_DCACHE
    SCB_EnableDCache();
#endif
    /* ART and prefetch only act on flash fetched over ITCM (0x00200000). */
    __HAL_FLASH_ART_ENABLE();
    __HAL_FLASH_PREFETCH_BUFFER_ENABLE();
    HAL_Init();
    if (!clock_init()) fatal("clock init (is the ST-LINK MCO reaching HSE?)");
    gpio_init();
    if (!vcp_init()) fatal("VCP init");
    setvbuf(stdout, NULL, _IONBF, 0);
    dwt_ok = bench_init();
}

bool button_is_down(void)
{
    return HAL_GPIO_ReadPin(BUTTON_PORT, BUTTON_PIN) == GPIO_PIN_SET;
}

void board_banner(const char *app)
{
    const uint32_t *uid = (const uint32_t *)UID_BASE;
    printf("\r\n=== BOOT %s ===\r\n", app);
    printf("sysclk_hz=%lu hclk_hz=%lu pclk1_hz=%lu pclk2_hz=%lu\r\n",
           (unsigned long)SystemCoreClock, (unsigned long)HAL_RCC_GetHCLKFreq(),
           (unsigned long)HAL_RCC_GetPCLK1Freq(), (unsigned long)HAL_RCC_GetPCLK2Freq());
    printf("flash_wait_states=%lu overdrive=%d art=%d prefetch=%d\r\n",
           (unsigned long)(FLASH->ACR & FLASH_ACR_LATENCY),
           (PWR->CSR1 & PWR_CSR1_ODSWRDY) != 0,
           (FLASH->ACR & FLASH_ACR_ARTEN) != 0, (FLASH->ACR & FLASH_ACR_PRFTEN) != 0);
    printf("icache=%s dcache=%s dwt=%s\r\n",
           (SCB->CCR & SCB_CCR_IC_Msk) ? "on" : "off",
           (SCB->CCR & SCB_CCR_DC_Msk) ? "on" : "off",
           dwt_ok ? "running" : "NOT RUNNING");
    printf("uid=%08lX-%08lX-%08lX flash_kb=%u\r\n", (unsigned long)uid[2],
           (unsigned long)uid[1], (unsigned long)uid[0],
           *(const uint16_t *)FLASHSIZE_BASE);
    printf("compiler=gcc %s\r\n", __VERSION__);
    printf("flags=%s\r\n", BUILD_FLAGS);
    printf("git=%s\r\n", GIT_HASH);
}
