# Demo fixture（仿真固件 ELF）

这个目录里的 `demo_firmware.elf` 是 mock 后端使用的固定测试数据：一个真实的、被链接成
ARM Thumb（Cortex-M3）格式的 ELF 文件，导出若干变量符号。**它不是可启动的固件**，只用来
给 mock 后端提供真实的符号名、地址、大小和段落布局。

| 文件 | 用途 |
| --- | --- |
| `demo_firmware.c` | 变量声明和常量表；每行注释说明 mock 如何生成它的值 |
| `demo_firmware.ld` | 最小链接脚本：FLASH `0x08000000`、RAM `0x20000000`，与 STM32F103RC 的地址布局一致 |
| `demo_firmware.elf` | 已提交的预编译产物（约 9 KB），测试和 mock 演示不需要工具链 |

ELF 里共有 10 个已分配的 `STT_OBJECT` 符号：mock 模拟其中 9 个（`g_pos` `g_err` `g_base`
`g_kp` `g_lost` `g_flags` `g_pwm` `g_temp` `g_history`），`g_lut` 是 `.rodata` 里的
常量表，mock 直接返回 ELF 镜像里的字节。`demo_fw_entry` 是函数（`STT_FUNC`），不会被
`list_symbols` 当成变量列出。

## 重新编译（可选）

需要 `arm-none-eabi-gcc`（本仓库提交的 ELF 由 Arm GNU Toolchain 14.2.1 生成）。在本目录执行：

```bash
arm-none-eabi-gcc -mcpu=cortex-m3 -mthumb -Os -ffreestanding -fno-common \
  -nostdlib -nostartfiles -g0 -Wl,--build-id=none \
  -Wl,-T,demo_firmware.ld -o demo_firmware.elf demo_firmware.c
```

Windows PowerShell 里带逗号的参数需要加引号：

```powershell
arm-none-eabi-gcc -mcpu=cortex-m3 -mthumb -Os -ffreestanding -fno-common -nostdlib -nostartfiles -g0 '-Wl,--build-id=none' '-Wl,-T,demo_firmware.ld' -o demo_firmware.elf demo_firmware.c
```

查看符号：

```bash
arm-none-eabi-readelf -s demo_firmware.elf
```

修改 `demo_firmware.c` 里的变量名或大小时，需要同步更新
`src/stm32_probe_mcp/backends/mock.py` 的 `SIMULATED_FORMATS` 和 `render_mock_symbol`，
以及依赖具体数值的测试。把其他固件的 ELF 传给 mock 后端会在启动时报错，这是有意为之：
mock 只模拟这一份演示固件，不会假装能解释任意固件。
