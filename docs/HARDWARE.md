# 真机使用与验证指南（pyOCD / ST-Link / SWD）

> **当前状态（v0.1.0）：未在真实硬件上验证。**
> 构建这个版本时 `python -m pyocd list` 输出 `No available debug probes are connected`，
> 所以 pyOCD 后端只做了三件事：对照 pyOCD 0.46.1 源码核对 API 与选项、用伪造的 pyocd
> 模块测试接线/选项/错误处理、把未验证的部分明确写在这里。下面的步骤是给拿到 ST-Link
> 和 STM32 板子的人做首次验证用的清单，不代表已经通过。

## 1. 需要什么

- 一块 ST-Link（ST-Link/V2、V2-1 或兼容调试器；pyOCD 是否识别取决于其固件与驱动）。
- 一块 3.3 V 的 STM32 目标板（默认假设 STM32F103RC；其他型号用 `--target` 指定，先用
  `pyocd list --targets` 确认 pyOCD 认识它）。
- 杜邦线、目标板自己的 3.3 V 供电、一台装了本项目的电脑。
- 一份**未被 strip** 且与板上正在运行的固件完全一致的 ELF 文件（同一个构建产物）。

注意：仓库里的 `demo_firmware.elf` 是给 mock 用的数据布局夹具，**不是可运行的固件**，
不能烧到板子上用来验证真机读取。请使用你自己的工程固件。

## 2. 接线（SWD）

| ST-Link | 目标板 | 说明 |
| --- | --- | --- |
| SWDIO | SWDIO（STM32F103 通常是 PA13） | 数据线 |
| SWCLK | SWCLK（通常是 PA14） | 时钟线 |
| GND | GND | 必须共地 |
| VTref / 3.3 V 参考脚（若你的调试器有） | 目标板的 3.3 V 参考 | 按你的调试器手册接；它可能只是电平采样输入 |

补充：

- 目标板用**自己的 3.3 V 电源**供电。不要想当然地把调试器的 3.3 V 输出脚接到目标板电源，
  更不要把两个 3.3 V 电源输出直接并在一起；不确定时只接 SWDIO、SWCLK、GND，并按调试器
  手册确认参考电压接法。不要把 5 V 接到 SWD 信号线上。
- NRST 是可选的复位线，本服务器不会主动驱动复位；需要时按调试器手册连接。
- BOOT0 = 0、BOOT1 = 0，让芯片从主 Flash 启动。
- 确认固件没有把 PA13/PA14 重映射成普通 GPIO，也没有在低功耗模式下关闭调试时钟，否则
  SWD 可能连不上。这些是目标板特有的问题，本项目无法替你判断。
- 只用一块调试器独占访问目标。J-Link、其他 IDE 的调试会话或 ST-Link Utility 同时占用
  ST-Link 时，pyOCD 可能找不到探针或连接失败。

## 3. 安装与自检

```bash
python -m pip install -e ".[hardware]"
python -c "import pyocd; print(pyocd.__version__)"
python -m pyocd list
```

- `pip` 安装的是可选依赖 `pyocd>=0.46,<1`；mock 模式不需要它。
- `python -m pyocd list` 应列出你的 ST-Link。若显示没有探针，先解决 USB/驱动/占用问题，
  不要继续。
- `python -m pyocd list --targets` 可以查看内置目标名，例如 `stm32f103rc`。

## 4. 选一份可用于符号读取的 ELF

- 使用固件构建目录里的 `.elf`（keil/iar 工程请导出 ELF；本项目只解析 ELF 的 `.symtab`，
  不解析 `.axf`、`.hex`、`.bin`、`.map`）。
- 需要至少保留符号表；`arm-none-eabi-readelf -s build/firmware.elf` 应能看到你的变量，例如
  一个全局计数器。`list_symbols` 只列出同时满足以下条件的符号：类型 `STT_OBJECT`、
  `st_size > 0`、所在 section 带 `SHF_ALLOC`、地址非 0、位于 32 位地址空间内。
  函数、调试信息里的符号、未定义符号不会列出。
- ELF 必须和烧录到板子上的固件来自**同一次构建**：地址和大小对不上时，读取不会报错但值
  没有意义。

## 5. 运行

用源码或安装后的命令行都可以（默认后端是 mock，必须显式写 `--backend pyocd`）：

```bash
stm32-probe-mcp --backend pyocd --elf D:/work/fw/build/firmware.elf --target stm32f103rc --frequency 1000000
```

源码运行（PowerShell）：

```powershell
$env:PYTHONPATH = "src"
python -m stm32_probe_mcp --backend pyocd --elf D:/work/fw/build/firmware.elf --target stm32f103rc --frequency 1000000
```

参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--backend` | `mock` | 必须显式改为 `pyocd` 才会尝试访问探针 |
| `--elf` | pyocd 时必填 | 你正在运行的固件的未 strip ELF |
| `--target` | `stm32f103rc` | pyOCD 目标名 |
| `--frequency` | `1000000` | SWD 时钟，Hz；CLI 接受 1000..50000000 |
| `--probe-id` | 自动选择 | 只使用一个探针时可以留空；多个探针时填 pyOCD 唯一 ID 的子串 |

服务器是 stdio MCP 服务，直接运行会等待 JSON-RPC 输入，不会打印提示符。建议用 MCP 客户端
或 `examples/client_demo.py` 的同样方式连接。pyOCD 后端是**首次调用工具时惰性连接**：
`list_symbols` 只读 ELF、不连接；`probe_info` 会连接以报告真实目标名；读取类工具会连接。
pyOCD 未安装或没有探针时，工具返回 `isError` 文本错误，服务器进程不崩溃。

## 6. 首次真机验证清单

建议从一块可以随时断电恢复、没有危险执行机构的实验板开始。连好后依次确认：

1. `probe_info` 返回 `backend: "pyocd"`、`is_mock: false`、`read_only: true`，`target` 与
   你板上的芯片一致，`frequency_hz` 是设定值。
2. `list_symbols` 的结果与 `arm-none-eabi-readelf -s firmware.elf` 里的数据符号对应
   （名字、地址、大小一致）。
3. `read_symbol` 读一个你在固件里已知值的标量（例如调试时人为设成 1234 的 `g_kp`），确认
   十六进制/数值与预期一致。
4. `read_memory` 读取同一符号的地址和长度，确认 `hex` 与 `read_symbol` 的 `raw_hex` 相同。
5. 在目标持续运行、没有其他调试器的情况下读取一个自增计数器或心跳变量，间隔读取几次，
   确认值在变化（不是接上调试器后就停住了）。用 `sample_symbol` 取一小段（例如
   `period_ms=100, duration_ms=1000`）看数值是否合理、调用是否在有限时间内返回。
6. 结束会话（客户端退出或关闭 stdin）后，确认目标仍正常运行，没有意外复位或保持暂停。
7. 记录：芯片型号、板子、ST-Link 固件/驱动版本、pyOCD 版本、`--frequency`、结果与异常。
   如有条件，测试低功耗/看门狗场景，并记录读失败时的错误文本。

以上任一项失败都属于 v0.1.0 的未验证风险；请先修代码和测试，再在 README 里把状态改为已
验证，并补充真机环境信息。不要在未做验证的情况下把"硬件已测试"写进文档。

## 7. 连接行为与源码依据（pyOCD 0.46.1）

后端调用 `ConnectHelper.session_with_chosen_probe(blocking=False, return_first=True,
unique_id=<id or None>, auto_open=False, options={...})`，随后只调用 `session.open()`、
`session.target.read_memory_block8(address, length)` 和 `session.close()`。选项：

| 选项 | 值 | 目的 | 在 pyOCD 0.46.1 源码中的依据 |
| --- | --- | --- | --- |
| `target_override` | `--target` | 指定目标 | `pyocd/core/options.py` |
| `frequency` | `--frequency` | SWD 时钟 | `pyocd/core/session.py::open` 调用 `set_clock` |
| `dap_protocol` | `swd` | 使用 SWD 而非 JTAG | `pyocd/core/options.py` |
| `connect_mode` | `attach` | 跳过默认的连接时 halt | `pyocd/coresight/coresight_target.py::perform_halt_on_connect` 中 `mode != 'attach'` 才 halt |
| `auto_unlock` | `false` | 关掉 pyOCD 默认开启的自动解锁路径；部分目标（nRF/Kinetis 等）会据此擦除芯片 | `pyocd/core/options.py` 默认 `True`；`target/family/target_nRF52.py` 等目标读取该选项 |
| `resume_on_disconnect` | `false` | 关闭会话时不调用 resume，避免改变别人留下的暂停状态 | `pyocd/board/board.py::uninit`、`pyocd/coresight/cortex_m.py::disconnect` |
| `cache.enable_memory` | `false` | 每次读取直达目标，避免采样读到缓存里的旧值 | `pyocd/core/options.py`、`pyocd/core/soc_target.py` |

这些依据是对已安装 pyOCD 0.46.1 源码的核对，不是实机验证结论。pyOCD 其他版本、兼容调试器
或带 read-protection 的芯片可能行为不同。

**`attach` 不等于零影响。** 调试器仍然要接触调试端口并通过 AHB-AP 读内存：这会占用总线、
拖慢目标代码，可能让看门狗、低功耗模式或对时序敏感的外设出现不同表现；目标休眠/复位时
读取可能失败；调试器也可能被其他调试会话抢占。只在你有把握的安全台架环境连接，不要对
在运行关键任务的设备做实验。`auto_unlock=false` 让受保护芯片更可能直接连接失败，而不是
被擦除；这是有意的取舍，不要为了连上去而改成自动解锁。也要注意：STM32F103 的目标代码
在 pyOCD 0.46.1 里并不读取 `auto_unlock`，所以它只是关掉了这条通用路径，不等于对任意
读保护芯片都有"绝不擦除"的保证。

## 8. 故障排查

| 现象 | 优先检查 |
| --- | --- |
| `pyOCD is not installed` | `pip install -e ".[hardware]"`；确认运行服务器的是同一个 Python |
| `no pyOCD-compatible debug probe found` | USB 线/口、ST-Link 驱动、`pyocd list`、是否被其他程序占用、是否需要 `--probe-id` |
| `pyOCD could not connect to target ...` | SWD 接线、共地、目标供电、`--target` 拼写、SWD 引脚是否被固件禁用；把 `--frequency` 降到例如 `100000` 再试 |
| `pyOCD memory read failed at 0x...` | 地址是否属于可读内存、目标是否在 sleep/复位/看门狗重启、ELF 是否匹配；在安全条件下重试 |
| `no ELF symbol table (.symtab)` | 换了 strip 过的 ELF；重新构建并保留符号 |
| `unknown symbol` | 名字大小写/拼写；`list_symbols` 查询；该符号是否被优化掉或不是数据对象 |
| 读到的值像随机数/全 0 | ELF 与板上固件不是同一次构建；目标没在运行；读的是未初始化内存 |

如果目标在连接后停止运行或反复复位：立刻断开，检查是否用了错误的选项或代码被改动（本仓库
不应出现 halt/reset/写操作调用），记录现象并降低频率重试。不要在有安全风险的设备上继续。

## 9. 未覆盖的内容

- 真实 ST-Link、真实 STM32、真实 pyOCD 探针、读保护芯片、低功耗模式、多探针环境均未验证。
- 未实现：写内存、擦除/烧录、复位、halt、RTOS 感知、DWARF 局部变量/结构体布局、跟踪。
  v0.1.0 只是按 ELF 数据符号读取内存的工具。
