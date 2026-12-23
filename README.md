# stm32-probe-mcp

**让 AI 编程代理按 ELF 符号只读查看 STM32 固件变量，不再把 RAM 地址写死在脚本里。**

> Read-only MCP server for inspecting STM32 firmware variables through ELF symbols and ST-Link/SWD — with a deterministic mock backend for hardware-free demos and tests.

`v0.1.0` · Python ≥ 3.10 · MIT · stdio MCP

> **验证状态**
> mock 后端、ELF 解析和真实 MCP stdio 协议有自动化测试覆盖并在本机跑通；
> **pyOCD 真机路径未在真实硬件上验证**——构建时 `python -m pyocd list` 报告没有探针。
> 真机使用前请阅读 [真机使用与验证指南](docs/HARDWARE.md) 里的风险与清单。

## 为什么做这个

每次重新编译，链接器都可能移动 `.bss` / `.data` 里的变量地址。把 `0x2000044C` 这类地址写进
调试脚本、让 AI 代理靠猜地址或扫描内存，很容易读到旧位置或别的变量。

`stm32-probe-mcp` 把两件可靠的事交给工具：

1. 从**未 strip 的固件 ELF** 里读符号表，得到变量的真实地址和大小；
2. 通过一个**只读后端**读目标内存，并按类型解码。

它把这两个能力包装成 MCP（Model Context Protocol）stdio 服务，让支持 MCP 的 AI 编程代理
调用 `list_symbols`、`read_symbol`、`read_memory`、`sample_symbol`，而不是自己拼地址。
没有硬件时，同一个 ELF 夹具可以配一个确定性 mock 后端，端到端演示和测试整套协议。

## 实测演示

在仓库根目录执行（无需安装，也不需要硬件）：

```powershell
$env:PYTHONPATH = "src"; $env:PYTHONUTF8 = "1"
python examples/client_demo.py
```

`examples/client_demo.py` 会启动服务器子进程，用官方 `mcp` 客户端库完成 `initialize`，
列出工具并逐个调用。以下是一次真实输出的节选（省略了重复的 mock 状态字段和部分元数据；
ELF 绝对路径已脱敏为 `<repo>`，采样时间戳随环境变化）：

```text
server: stm32-probe-mcp 0.1.0
tools: probe_info, list_symbols, read_symbol, read_memory, sample_symbol

--- probe_info {}
{
  "elf": "<repo>\\src\\stm32_probe_mcp\\fixtures\\demo_firmware.elf",
  "symbol_count": 10,
  "backend": "mock",
  "mode": "mock",
  "is_mock": true,
  "target": "mock-demo",
  "notice": "MOCK: simulated values from deterministic tick-based model; no hardware was accessed.",
  "read_only": true
}

--- read_symbol {"symbol": "g_pos", "format": "int32"}
{
  "symbol": "g_pos",
  "address": "0x20000008",
  "symbol_size": 4,
  "format": "int32",
  "length": 1,
  "values": [0],
  "raw_hex": "00000000",
  "is_mock": true,
  ...
}

--- read_memory {"address": "0x08000014", "length": 8}
{
  "address": "0x08000014",
  "length": 8,
  "hex": "4433221188776655",
  "words": ["0x11223344", "0x55667788"],
  "padded_bytes": 0,
  ...
}

--- sample_symbol {"symbol": "g_pos", "format": "int32", "period_ms": 100, "duration_ms": 500}
{
  "count": 5,
  "timestamps_ms": [0.0, 109.0, 203.0, 312.0, 406.0],
  "values": [75, 100, 125, 150, 175],
  "summary": {"count": 5, "min": 75, "max": 175, "first": 75, "last": 175},
  "elapsed_ms": 500.0,
  ...
}
```

上面每一次工具响应都同时带有 `backend: "mock"`、`is_mock: true` 和
`notice` 中的 `MOCK`，不会和真机读数混淆。

## 功能特性

- **按符号取值**：`list_symbols` / `read_symbol` 直接从 ELF `.symtab` 取地址与大小，不猜地址、
  不扫描内存、不依赖硬编码 RAM 地址。
- **五种只读工具**：`probe_info`、`list_symbols`、`read_symbol`、`read_memory`、
  `sample_symbol`。没有写内存、擦除、烧录、复位或暂停工具。
- **类型解码**：`uint8` / `int8` / `uint16` / `int16` / `uint32` / `int32` / `float32` /
  `hex`，小端序；支持数组长度限制与截断标记。
- **有界调用**：单次内存读取 ≤ 256 字节，符号读取 ≤ 256 个元素，采样 ≤ 10 秒且 ≤ 1000 个
  样本；采样循环结束后才返回，没有后台线程。
- **确定性 mock**：内置 9 KB 的小型 ARM ELF 夹具，9 个变量按逻辑 tick 生成可复现的序列，
  常量表直接取 ELF 镜像；不需要硬件、工具链或网络。
- **按需连接的真机后端**：用 `pyocd`（可选依赖）以 `attach`、无自动解锁、关闭内存缓存的
  方式连接 ST-Link/SWD；只调用读内存 API。**v0.1.0 未在真机验证**，详见下文与
  [docs/HARDWARE.md](docs/HARDWARE.md)。
- **真实协议测试**：测试用官方 `mcp` 客户端经 stdio 启动服务器，完成握手、`list_tools`、
  `call_tool`，而不是只测 Python 函数。

## MCP 工具

所有工具在 MCP 协议层标注 `readOnlyHint: true`、`destructiveHint: false`、
`idempotentHint: true`、`openWorldHint: false`。每个工具的返回都带
`backend`、`mode`、`is_mock`、`target`、`notice`、`read_only: true`。

| 工具 | 作用 | 参数（默认值与限制） | 返回要点 |
| --- | --- | --- | --- |
| `probe_info` | 报告当前后端和 ELF 信息 | 无 | `backend`（`mock`/`pyocd`）、`elf`、`symbol_count`、`target`、`mode`、`is_mock`、`read_only`；pyocd 后端还会返回 `frequency_hz` 并触发一次惰性连接 |
| `list_symbols` | 按子串列出 ELF 中的数据符号 | `query`（大小写不敏感子串，默认空）；`limit` 默认 50，范围 1..200 | `total_matches`、`returned`、`truncated`、`symbols[]`（`name`、`address` 十六进制字符串、`size`、`type`、`section`、`binding`） |
| `read_symbol` | 读取一个具名符号并按格式解码 | `symbol`；`format` 默认 `uint32`；`length` 为元素个数，默认 `min(可用元素数, 64)`，显式值 1..256 且不能超过符号可用元素数 | `values[]`、`raw_hex`、`address`、`symbol_size`、`length`、`bytes_read`、`available_elements`、`truncated`、`ignored_trailing_bytes` |
| `read_memory` | 读取指定地址的原始字节 | `address` 为整数或十进制/`0x` 十六进制字符串；`length` 默认 16，范围 1..256 | `address`、`length`、`hex`、`words[]`（小端 u32 十六进制，末尾不足 4 字节时补零）、`padded_bytes`、`words_little_endian` |
| `sample_symbol` | 在限定时间内周期读取符号的第一个元素 | `symbol`；`format` 默认 `uint32`，仅数值格式；`period_ms` 默认 100，范围 1..60000；`duration_ms` 默认 1000，范围 1..10000 | `timestamps_ms[]`（相对起始时间）、`values[]`、`summary`（`count`/`min`/`max`/`first`/`last`）、`count`、`elapsed_ms`、`sample_cap`（1000）、`sample_cap_reached` |

补充说明：

- `list_symbols` 只包含类型 `STT_OBJECT`、`st_size > 0`、位于带 `SHF_ALLOC` 标志的 section、
  地址非 0 且位于 32 位地址空间内的符号。函数（`STT_FUNC`）和调试专用符号不会列出。
  同名符号只保留一条，优先非 `LOCAL` 的定义。
- 数组默认返回至多 64 个元素；可用 `length` 显式指定 1..256 个元素。格式宽度不能大于符号
  大小（例如对 1 字节的 `g_flags` 用 `uint32` 会报错并提示换窄格式）。符号大小不是元素宽度
  整数倍时，尾部字节被忽略并在 `ignored_trailing_bytes` 中报告。
- `hex` 格式按字节返回 `"0xNN"` 字符串，一个字节一个元素。
- `sample_symbol` 只采样第一个元素，所以数组要从第 0 个元素开始看；它不接受 `hex` 格式
  （汇总需要数值）。固定节拍以调用开始时刻为锚点；如果某次读取拖慢了节奏，会跳过错过的
  节拍而不是突发补读；到达 `duration_ms` 或 1000 个样本即停止。
- 参数校验失败、未知符号、越界长度等都会成为 MCP 工具错误（`isError: true`）并带有可读
  的说明；校验失败不会推进 mock 的 tick。

## 安装与快速开始

要求 Python ≥ 3.10。本版本在 Windows + Python 3.12.10 上实测；mock 模式不需要编译器或硬件。

### 方式一：直接从源码运行（不安装）

在仓库根目录：

```powershell
# Windows PowerShell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python -m stm32_probe_mcp --version
python examples/client_demo.py
```

```bash
# bash / zsh
export PYTHONPATH=src
python -m stm32_probe_mcp --version
python examples/client_demo.py
```

MCP 服务器本身的 mock 启动命令是（默认后端就是 mock，`--elf` 在 mock 下可省略，省略时用
内置夹具）：

```powershell
python -m stm32_probe_mcp --backend mock --elf src/stm32_probe_mcp/fixtures/demo_firmware.elf
```

它是 stdio 服务：启动后等待来自 stdin 的 JSON-RPC 消息，不会打印菜单或退出。要交互体验，
请把它配置进 MCP 客户端，或运行 `examples/client_demo.py`。

### 方式二：可编辑安装

```bash
python -m pip install -e .
stm32-probe-mcp --version
stm32-probe-mcp --backend mock --elf src/stm32_probe_mcp/fixtures/demo_firmware.elf
```

安装后 `stm32-probe-mcp` 与 `python -m stm32_probe_mcp` 等价。mock 模式只需要
`mcp` 与 `pyelftools`；`pyocd` 是可选硬件依赖：

```bash
python -m pip install -e ".[hardware]"   # 或者 pip install pyocd
```

### 运行测试

```powershell
# Windows PowerShell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -t . -v
```

```bash
# bash
PYTHONPATH=src python -m unittest discover -s tests -t . -v
```

本机实测记录（Windows 11，Python 3.12.10，mcp 1.27.2，pyOCD 0.46.1，pyelftools 0.33，
`python -m pyocd list` 报告没有探针）：

```text
Ran 55 tests in 37.109s
OK
```

测试只使用标准库 `unittest`（不需要 pytest）和包本身的依赖；不需要硬件、编译器或网络。
其中 `tests/test_mcp_stdio.py` 会真正以子进程启动 `python -m stm32_probe_mcp`，通过
`mcp.client.stdio.stdio_client` + `ClientSession` 握手并调用工具；`tests/test_pyocd_backend.py`
用伪造的 pyocd 模块验证连接选项和错误处理（这**不是**真机测试）。

## Mock 后端与演示固件

mock 后端只模拟随包发布的 `demo_firmware.elf`。那是一份真实的、链接为 Cortex-M3 Thumb 的
ARM ELF，大小为约 9 KB，**不是可启动固件**；它只提供真实的符号名、地址、大小和
`.data`/`.bss`/`.rodata` 布局。源文件在
[`src/stm32_probe_mcp/fixtures/`](src/stm32_probe_mcp/fixtures/)，重新编译命令见
[fixtures/README.md](src/stm32_probe_mcp/fixtures/README.md)。

mock 的逻辑时钟是 `tick` 计数器：**每成功调用一次后端读取，tick 加一**；同一次读取里跨
多个符号的字节来自同一个 tick 状态；`probe_info`、`list_symbols` 和失败的参数校验不改变
tick；`sample_symbol` 的每个样本各推进一个 tick。相同的调用顺序总是得到相同的序列。

| 符号 | C 类型 | 字节 | tick = n 时的模拟值 |
| --- | --- | --- | --- |
| `g_pos` | `int32_t` | 4 | 三角波：`0, 25, …, 500, 475, …, 25, 0`（周期 40 tick） |
| `g_err` | `int32_t` | 4 | `g_pos - 250` |
| `g_base` | `int32_t` | 4 | 常量 `120` |
| `g_kp` | `int32_t` | 4 | 常量 `3` |
| `g_lost` | `uint32_t` | 4 | `n // 4` |
| `g_flags` | `uint8_t` | 1 | `n & 0x07` |
| `g_pwm` | `int16_t` | 2 | `int(g_err * g_kp / 4)`，向零截断 |
| `g_temp` | `float`（float32） | 4 | `25.0 + 2.0 * sin(0.25 * n)`，按 float32 存 |
| `g_history` | `uint8_t[16]` | 16 | `g_history[i] = (n + 7*i) & 0xFF` |
| `g_lut` | `const uint32_t[4]`（`.rodata`） | 16 | **不模拟**，直接取 ELF 镜像：`0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00` |

mock 的内存读取规则：先取 ELF `PT_LOAD` 镜像（未覆盖的字节为 0），再把当前 tick 的模拟变量
覆盖上去。所以 `read_memory` 也能读到常量表，并能一次读出相邻变量。
`read_symbol("g_lut", "uint32")` 的原始字节是 `4433221188776655ccbbaa9900ffeedd`。

把别的 ELF 传给 `--backend mock` 会在启动时失败退出（码 2）并说明缺少哪些演示符号；mock
不会假装能解释任意固件。真机固件请用 `--backend pyocd`。

## 连接真实硬件（pyOCD，未在真机验证）

```bash
python -m pip install -e ".[hardware]"
python -m pyocd list                 # 应列出你的 ST-Link
stm32-probe-mcp --backend pyocd --elf D:/work/fw/build/firmware.elf --target stm32f103rc --frequency 1000000
```

- 默认后端是 mock；只有显式 `--backend pyocd` 才会尝试访问探针。`--elf` 在 pyocd 下必填，
  必须与板上运行的固件来自同一次未 strip 的构建。
- `--target` 默认 `stm32f103rc`；其他芯片请用 `pyocd list --targets` 查到名字再传。
  `--frequency` 单位 Hz，默认 1000000，CLI 允许 1000..50000000；`--probe-id` 可选，用于
  多个探针时按唯一 ID 子串筛选。
- 连接是**惰性且只做一次**的：首次需要访问探针的工具调用时才枚举并打开会话，之后复用；
  `list_symbols` 不连接。`probe_info` 会连接以报告真实目标名，所以无探针时它会返回工具错误。
- 会话选项（对照已安装的 pyOCD 0.46.1 源代码核对）：`connect_mode="attach"`（跳过默认的
  连接时 halt）、`dap_protocol="swd"`、`auto_unlock=False`、`resume_on_disconnect=False`、
  `cache.enable_memory=False`（每次读取直达目标）。后端只调用
  `read_memory_block8(address, length)`，不调用任何写、擦除、烧录、复位或 halt 方法。
- pyOCD 没安装、找不到探针、连接失败或读内存失败时，工具返回带原因的错误文本；服务器
  进程继续运行。`pyocd` 只在真正连接时才导入，mock 模式不需要它。

**但请务必知道：** `attach` 不等于对目标零影响；调试器读内存仍可能占用总线、扰动时序，
看门狗/低功耗模式/读保护芯片都可能带来意外。**v0.1.0 没有在真实 ST-Link + STM32 上运行
过**，现状只是源码核对 + 伪造 pyocd 模块的接线测试。首次上真机前请阅读
[docs/HARDWARE.md](docs/HARDWARE.md)：接线、验证清单、排查表和限制都在那里。

## MCP 客户端配置

任何支持 stdio MCP 的客户端都可以用下面的通用 `mcpServers` 结构（例如 Claude Desktop 等；
具体配置文件位置以你使用的客户端文档为准）。更多可直接使用的样例见
[`examples/mcp_config.mock.json`](examples/mcp_config.mock.json) 与
[`examples/mcp_config.pyocd.json`](examples/mcp_config.pyocd.json)。

mock（已安装后）：

```json
{
  "mcpServers": {
    "stm32-probe-mock": {
      "command": "stm32-probe-mcp",
      "args": ["--backend", "mock"]
    }
  }
}
```

真机（把 `--elf` 换成你自己的未 strip 固件）：

```json
{
  "mcpServers": {
    "stm32-probe": {
      "command": "stm32-probe-mcp",
      "args": [
        "--backend", "pyocd",
        "--elf", "D:/work/firmware/build/firmware.elf",
        "--target", "stm32f103rc",
        "--frequency", "1000000"
      ]
    }
  }
}
```

不安装、直接从源码运行时，把 `command` 换成 Python 解释器并用 `PYTHONPATH` 指向 `src`
（路径需要是绝对路径；Windows 路径可用正斜杠）：

```json
{
  "mcpServers": {
    "stm32-probe-mock": {
      "command": "python",
      "args": ["-m", "stm32_probe_mcp", "--backend", "mock"],
      "env": { "PYTHONPATH": "D:/path/to/stm32-probe-mcp/src" }
    }
  }
}
```

- 有些客户端启动子进程时不会继承终端的 `PATH`；如果报找不到 `stm32-probe-mcp`，把
  `command` 写成 `stm32-probe-mcp.exe`（或 Python 解释器）的绝对路径。
- 修改配置后重启客户端的 MCP 连接。先用 mock 验证工具可见，再切到 pyocd。
- pyocd 配置需要先安装 `[hardware]` 额外依赖。

## 架构与目录

```text
MCP 客户端（AI 代理 / IDE / MCP inspector …）
        │  JSON-RPC over stdio
        ▼
FastMCP server（server.py） — 仅暴露 5 个只读工具，协议层标注 readOnlyHint
        │
        ▼
ProbeService（service.py）— 参数校验、格式/长度/时长限制、小端解码、采样循环
        │                                   │
        │ 读取 ELF .symtab / PT_LOAD        │ 仅 read(address, length)
        ▼                                   ▼
ElfSymbols（elf.py，pyelftools）      MockBackend（tick 模型）  |  PyocdBackend（attach + read_memory_block8）
```

| 路径 | 内容 |
| --- | --- |
| `src/stm32_probe_mcp/server.py` | FastMCP 工具定义、参数 schema、工具描述 |
| `src/stm32_probe_mcp/service.py` | 校验与限制、解码、汇总、采样循环 |
| `src/stm32_probe_mcp/elf.py` | `ElfSymbols`：读取数据符号和只读 ELF 镜像 |
| `src/stm32_probe_mcp/backends/mock.py` | 确定性 mock 后端 |
| `src/stm32_probe_mcp/backends/pyocd.py` | 可选的 pyOCD 只读后端（惰性连接、错误包装） |
| `src/stm32_probe_mcp/cli.py` | `stm32-probe-mcp` / `python -m stm32_probe_mcp` 入口 |
| `src/stm32_probe_mcp/fixtures/` | 演示固件 C 源、链接脚本、预编译 ELF |
| `tests/` | ELF、mock、采样、CLI、pyOCD 接线和真实 MCP stdio 测试 |
| `examples/` | 可运行的客户端演示和 MCP 配置样例 |
| `docs/HARDWARE.md` | 真机接线、验证清单与风险 |
| `.github/workflows/ci.yml` | Python 3.12 + 安装 + 全套测试（仅 mock，不需要硬件） |

设计边界：`MemoryBackend` 协议只有 `read`、`status`、`describe`、`close`，没有写接口；
两个后端的公开可调用方法也只有这四个（有测试断言）。只读是代码结构，而不只是工具说明里的
一句承诺。

## 安全与限制

- **只读，但调试连接本身并非无扰动。** 服务器没有写、擦除、烧录、复位、halt 工具或后端
  方法；但连接调试器会接触 SWD 端口并读内存，可能影响运行时序、看门狗、低功耗模式或
  外设表现。只在安全台架环境连接；不要在运行关键任务的设备上尝试。
- **真机后端未验证。** v0.1.0 没有在真实硬件上验证 pyOCD 路径；`attach`、`auto_unlock`、
  `resume_on_disconnect`、`cache.enable_memory` 的作用是依据 pyOCD 0.46.1 源码设置的，
  不同 pyOCD 版本或目标可能不同。`auto_unlock=False` 在 pyOCD 里是通用选项，STM32F103 的
  目标代码并不读取它，所以它不是对任意读保护芯片"绝不擦除"的保证。
- **不是实时采样工具。** `sample_symbol` 是软件定时 + 逐次读取，每次读取之间有时间抖动；
  Windows 上 `time.monotonic()` 的分辨率在本机实测为 15.625 ms，多个样本的时间戳可能相同。
  它适合看慢变量趋势，不适合 µs 级时序结论，也不是逻辑分析仪。
- **不是通用调试器。** 只看 ELF 中已分配的全局/静态数据对象（`STT_OBJECT` 且有大小），
  不支持 DWARF 局部变量、结构体字段、位域、C++ 名称还原、RTOS 感知、多核或 64 位地址。
  没有符号的地址只能用 `read_memory` 按原始字节读取。
- **调用有界。** `read_memory` ≤ 256 字节；`read_symbol` ≤ 256 个元素（默认至多 64）；
  `list_symbols` 的 `limit` ≤ 200；`sample_symbol` 的 `duration_ms` ≤ 10000 且 ≤ 1000 个
  样本；`period_ms` ≤ 60000。采样调用同步阻塞直至结束（或到达上限），没有后台循环。
- **硬件读取可能合法地失败。** 地址未映射、目标在休眠/复位、被读保护、SWD 引脚被固件
  重映射、探针被占用、目标名不对、频率过高等都会成为工具错误，不会被伪造数据掩盖。
- **mock 不是硬件。** mock 的值是 tick 公式产生的确定序列，只用于演示和测试；它不模拟
  你的固件逻辑、中断、外设或故障。`target` 为 `mock-demo`，响应带 `MOCK` 提示。
- **ELF 必须匹配且未 strip。** 没有 `.symtab` 的 ELF 会被拒绝；stripped 固件、`.hex`/
  `.bin` 不支持。符号地址来自 ELF，不会核对板上的实际固件。

## Roadmap

- [ ] 在真实 STM32F103RC + ST-Link 上完成 [docs/HARDWARE.md](docs/HARDWARE.md) 的验证清单，
  记录环境并把结果写回文档（成功或失败都要写）。
- [ ] 根据真机结果评估是否需要可配置的采样节拍补偿/抖动统计（当前只有时间戳、无统计）。
- [ ] 补充更多 Cortex-M 目标的使用示例（仍然只读，不扩大工具面）。
- [ ] 评估只读的 DWARF 类型布局（结构体字段）是否值得做；不改变只读边界。
- 非目标：写内存、擦除/烧录、复位、halt、实时跟踪、通用调试器功能。

## License 与致谢

本项目使用 [MIT License](LICENSE)，Copyright (c) 2026 fuhai-i。

构建时用到的第三方组件与参考（均为各自的许可证，不是本项目的一部分）：

- [Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk)（MIT）：
  `FastMCP`、`mcp` 客户端与 stdio 传输（实测 1.27.2）。
- [pyOCD](https://github.com/pyocd/pyOCD)（Apache-2.0）：可选的 ST-Link/SWD 后端（实测对照
  0.46.1 源码，未在真机运行）。
- [pyelftools](https://github.com/eliben/pyelftools)（public domain）：读取 ELF 符号表和段
  （实测 0.33）。
- Arm GNU Toolchain（`arm-none-eabi-gcc` 14.2.1）：仅用于编译演示固件夹具。

没有伪造的基准测试、用户数或“硬件已验证”声明；所有测试数字都来自本仓库的自动化测试。
