/* Phase 1: board self-test, then button -> blue LED toggle. */
#include <stdio.h>
#include "bench.h"
#include "board.h"
#include "stm32f7xx_ll_adc.h"

static void result(const char *name, bool ok)
{
    printf("[%s] %s\r\n", ok ? "PASS" : "FAIL", name);
}

/* DWT against SysTick. Both run from HCLK, so this checks the configuration
 * (tick reload, counter running), not the absolute frequency. */
static bool test_systick(void)
{
    uint32_t t = HAL_GetTick();
    while (HAL_GetTick() == t) { }
    uint32_t t0 = HAL_GetTick();
    uint64_t c0 = bench_now();
    while (HAL_GetTick() - t0 < 1000U) { }
    uint32_t cycles = (uint32_t)(bench_now() - c0);
    float err = 100.0f * ((float)cycles - (float)SystemCoreClock) / (float)SystemCoreClock;
    printf("dwt_cycles_per_1000_systick_ms=%lu error_pct=%.4f\r\n",
           (unsigned long)cycles, (double)err);
    return err < 1.0f && err > -1.0f;
}

/* Independent check: TIM5 CH4 captures the 32.768 kHz LSE crystal, which has
 * nothing to do with the HSE/PLL chain. */
static bool test_lse(void)
{
    __HAL_RCC_PWR_CLK_ENABLE();
    HAL_PWR_EnableBkUpAccess();
    bool fresh = !(RCC->BDCR & RCC_BDCR_LSERDY);
    RCC->BDCR |= RCC_BDCR_LSEON;
    uint32_t t0 = HAL_GetTick();
    while (!(RCC->BDCR & RCC_BDCR_LSERDY))
        if (HAL_GetTick() - t0 > 5000U) { printf("LSE did not start\r\n"); return false; }

    /* LSERDY comes before the crystal has fully settled. */
    if (fresh) HAL_Delay(2000);

    __HAL_RCC_TIM5_CLK_ENABLE();
    TIM5->CR1 = 0;
    TIM5->PSC = 0;
    TIM5->ARR = 0xFFFFFFFF;
    TIM5->OR = TIM_OR_TI4_RMP_1;                       /* TI4 <- LSE */
    TIM5->CCMR2 = TIM_CCMR2_CC4S_0 | TIM_CCMR2_IC4PSC; /* every 8th edge */
    TIM5->CCER = TIM_CCER_CC4E;
    TIM5->EGR = TIM_EGR_UG;
    TIM5->SR = 0;
    TIM5->CR1 = TIM_CR1_CEN;

    const uint32_t captures = 1024;
    uint32_t first = 0, last = 0;
    for (uint32_t i = 0; i <= captures; i++) {
        t0 = HAL_GetTick();
        while (!(TIM5->SR & TIM_SR_CC4IF))
            if (HAL_GetTick() - t0 > 100U) { printf("no LSE capture\r\n"); return false; }
        last = TIM5->CCR4;
        if (i == 0) first = last;
    }
    TIM5->CR1 = 0;

    /* APB1 prescaler is 4, so the timer clock is 2 * PCLK1 = SYSCLK / 2. */
    float tim_hz = (float)(last - first) * 32768.0f / (8.0f * (float)captures);
    float sys_hz = 2.0f * tim_hz;
    float err = 100.0f * (sys_hz - (float)SystemCoreClock) / (float)SystemCoreClock;
    printf("sysclk_measured_vs_lse_hz=%.0f error_pct=%.4f\r\n", (double)sys_hz, (double)err);
    return err < 1.0f && err > -1.0f;
}

static bool test_leds(void)
{
    const uint16_t leds[] = { LED_GREEN, LED_BLUE, LED_RED };
    bool ok = true;
    for (int rep = 0; rep < 2; rep++)
        for (int i = 0; i < 3; i++) {
            HAL_GPIO_WritePin(LED_PORT, leds[i], GPIO_PIN_SET);
            HAL_Delay(200);
            ok &= HAL_GPIO_ReadPin(LED_PORT, leds[i]) == GPIO_PIN_SET;
            HAL_GPIO_WritePin(LED_PORT, leds[i], GPIO_PIN_RESET);
        }
    return ok;
}

static bool test_rng(void)
{
    RNG_HandleTypeDef h = { .Instance = RNG };
    __HAL_RCC_RNG_CLK_ENABLE();
    if (HAL_RNG_Init(&h) != HAL_OK) return false;
    uint32_t v[4];
    for (int i = 0; i < 4; i++)
        if (HAL_RNG_GenerateRandomNumber(&h, &v[i]) != HAL_OK) return false;
    printf("rng=%08lX %08lX %08lX %08lX\r\n", (unsigned long)v[0], (unsigned long)v[1],
           (unsigned long)v[2], (unsigned long)v[3]);
    return v[0] != v[1] && v[1] != v[2] && v[2] != v[3] &&
           !(RNG->SR & (RNG_SR_SECS | RNG_SR_CECS));
}

static ADC_HandleTypeDef hadc;

static bool adc_read(uint32_t channel, uint32_t *avg)
{
    ADC_ChannelConfTypeDef c = { .Channel = channel, .Rank = ADC_REGULAR_RANK_1,
                                 .SamplingTime = ADC_SAMPLETIME_480CYCLES };
    if (HAL_ADC_ConfigChannel(&hadc, &c) != HAL_OK) return false;
    HAL_Delay(1);                                   /* sensor start-up */
    uint32_t sum = 0;
    for (int i = 0; i < 16; i++) {
        if (HAL_ADC_Start(&hadc) != HAL_OK) return false;
        if (HAL_ADC_PollForConversion(&hadc, 10) != HAL_OK) return false;
        sum += HAL_ADC_GetValue(&hadc);
    }
    *avg = (sum + 8) / 16;
    return true;
}

static bool test_temperature(void)
{
    __HAL_RCC_ADC1_CLK_ENABLE();
    hadc.Instance = ADC1;
    hadc.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV4;    /* 27 MHz */
    hadc.Init.Resolution = ADC_RESOLUTION_12B;
    hadc.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
    hadc.Init.NbrOfConversion = 1;
    hadc.Init.DataAlign = ADC_DATAALIGN_RIGHT;
    hadc.Init.ExternalTrigConv = ADC_SOFTWARE_START;
    if (HAL_ADC_Init(&hadc) != HAL_OK) return false;

    uint32_t ts, vref;
    if (!adc_read(ADC_CHANNEL_VREFINT, &vref) || !adc_read(ADC_CHANNEL_TEMPSENSOR, &ts))
        return false;
    int32_t cal1 = *TEMPSENSOR_CAL1_ADDR, cal2 = *TEMPSENSOR_CAL2_ADDR;
    if (vref == 0 || cal2 == cal1) return false;

    /* Factory values were taken at VDDA = 3.3 V; rescale to the actual VDDA. */
    float vdda = 3.3f * (float)*VREFINT_CAL_ADDR / (float)vref;
    float scaled = (float)ts * vdda / 3.3f;
    float temp = 30.0f + (scaled - (float)cal1) * 80.0f / (float)(cal2 - cal1);
    printf("ts_raw=%lu ts_cal1=%ld ts_cal2=%ld vdda_v=%.3f die_temp_c=%.1f\r\n",
           (unsigned long)ts, (long)cal1, (long)cal2, (double)vdda, (double)temp);
    return temp > 0.0f && temp < 90.0f && vdda > 3.0f && vdda < 3.6f;
}

/* Default CRC unit settings are CRC-32/MPEG-2, check value 0x0376E6E7. */
static bool test_crc(void)
{
    CRC_HandleTypeDef h = { .Instance = CRC };
    __HAL_RCC_CRC_CLK_ENABLE();
    h.Init.DefaultPolynomialUse = DEFAULT_POLYNOMIAL_ENABLE;
    h.Init.DefaultInitValueUse = DEFAULT_INIT_VALUE_ENABLE;
    h.Init.InputDataInversionMode = CRC_INPUTDATA_INVERSION_NONE;
    h.Init.OutputDataInversionMode = CRC_OUTPUTDATA_INVERSION_DISABLE;
    h.InputDataFormat = CRC_INPUTDATA_FORMAT_BYTES;
    if (HAL_CRC_Init(&h) != HAL_OK) return false;
    static uint8_t msg[] = "123456789";
    uint32_t crc = HAL_CRC_Calculate(&h, (uint32_t *)msg, 9);
    printf("crc32_mpeg2=%08lX expected=0376E6E7\r\n", (unsigned long)crc);
    return crc == 0x0376E6E7U;
}

int main(void)
{
    board_init();
    board_banner("bringup");

    result("systick_vs_dwt", test_systick());
    result("lse_vs_sysclk", test_lse());
    result("leds_readback", test_leds());
    result("rng", test_rng());
    result("temperature", test_temperature());
    result("crc", test_crc());
    result("button_idle_low", !button_is_down());
    printf("SELFTEST DONE. Press the blue USER button: it toggles LD2 (blue).\r\n");

    bool stable = false, raw_prev = false;
    uint32_t changed = 0, beat = 0, presses = 0;
    for (;;) {
        uint32_t now = HAL_GetTick();
        bool raw = button_is_down();
        if (raw != raw_prev) { raw_prev = raw; changed = now; }
        if (raw != stable && now - changed >= 20U) {    /* debounce */
            stable = raw;
            if (stable) {
                HAL_GPIO_TogglePin(LED_PORT, LED_BLUE);
                printf("BUTTON press=%lu ld2=%d\r\n", (unsigned long)++presses,
                       HAL_GPIO_ReadPin(LED_PORT, LED_BLUE) == GPIO_PIN_SET);
            }
        }
        if (now - beat >= 500U) {
            beat = now;
            HAL_GPIO_TogglePin(LED_PORT, LED_GREEN);
            if (now % 2000U < 500U) printf("TICK ms=%lu\r\n", (unsigned long)HAL_GetTick());
        }
    }
}
