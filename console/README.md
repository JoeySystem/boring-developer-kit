# BORING 控制台社区源码 0.3.5

当前在仓库 main 上（`v0.1.0-preview.11` 开发包里是 0.3.0）；SDK 1.1.0 / API 1.1。此目录是独立的社区适配源码，官方安装包见 [安装说明](../docs/install-console.md)。

## 安装和运行

需要 Python `>=3.12,<3.14`；本次使用 Python 3.12。首次安装依赖需要网络。从本仓库根目录运行：

```bash
python3.12 -m venv console/.venv
console/.venv/bin/python -m pip install -e ./sdk/python -e './console[test]'
console/.venv/bin/python -m controller_config --demo ready
```

Windows 对应命令：

```powershell
py -3.12 -m venv console/.venv
console/.venv/Scripts/python.exe -m pip install -e ./sdk/python -e './console[test]'
console/.venv/Scripts/python.exe -m controller_config --demo ready
```

模拟设备不会连接硬件。真实连接时去掉 `--demo ready`，先退出正在运行的其他控制台/串口工具，避免同时占用设备。社区版使用独立应用设置、单实例名称、扩展 API 和登录启动项，官方应用的本地草稿不会自动迁移。

运行扩展只需要仓库根目录的 SDK 和 `examples/extensions/`，不需要复制进 `console/`。脚本使用控制台注入的 API 地址，不要硬编码官方宿主的本地服务名。

## 公开适配与认证

- 系统字体替换内部 BORING 5R 字库，不附官方图标；窗口标记 Community。`digital_font.py` 和 `Boring5RLabel` 保留调用入口，字体绘制实现不同。
- 根目录 `protocol/` 是唯一协议和演示数据来源，不能只复制 `console/` 就丢掉这些资源。
- 认证、配置确认和更新客户端源代码保留。源码开发态及原生包 production 策略沿用原设计；production 不接受测试根或缺失认证能力的设备。
- 社区构建不能生成生产身份，不包含生产私钥或签发工具。
- `firmware-source.json` 和 `app-update-source.json` 均未配置服务；源码构建不会加入官方应用更新渠道。维护包不在开发包中，官方导入要求有效的发布者签名。旧无签名维护 ZIP 不能直接通过此入口。
- 0.3.0 为界面重做版（Mode / Prompt / Settings、方块墙、三步蓝牙连接、遇到问题提示词等）；0.3.1～0.3.5 加了停手自动写入设备、固件更新误报修复、写入中断后续写等，见 [源码说明](../docs/console-source.md)。社区版不含豆包和 WorkBuddy 状态灯联动（占位模块始终显示未运行）、3D 模型与连接动画、新手引导动画、内置界面字体和内置恢复固件。具体范围见 [本轮变化](../docs/console-source.md)，自定义固件入口限制见 [固件维护边界](../docs/firmware-maintenance.md)。
- 可交互设备示意由 Qt 简单绘制；不附 Blender/STEP 产品模型、官方图标、固件屏幕素材或 Companion 引导素材，文字引导保留。

## 测试与构建

测试请**一个文件开一个进程**来跑，不要用一条 `pytest` 命令跑整套：几百个测试文件都在同一个进程里创建和销毁 Qt 窗口与子进程，跑到一部分时进程可能直接崩溃（SIGSEGV，栈在 QProcess 析构里），按文件分开跑就正常。从仓库根目录运行（macOS 无窗口测试用 `QT_QPA_PLATFORM=offscreen:configfile=console/tests/offscreen.json`）：

```bash
for f in console/tests/test_*.py; do
  QT_QPA_PLATFORM=offscreen:configfile=console/tests/offscreen.json console/.venv/bin/python -m pytest -q "$f" || echo "FAILED: $f"
done
console/.venv/bin/python -m pytest -q tests/test_public_materials.py
```

Windows 对应命令：

```powershell
$env:QT_QPA_PLATFORM = "offscreen:configfile=console/tests/offscreen.json"
Get-ChildItem console/tests/test_*.py | ForEach-Object {
  console/.venv/Scripts/python.exe -m pytest -q $_.FullName
  if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $($_.Name)" }
}
```

只想快速检查认证、扩展和协议，可只跑其中几个文件，同样每个文件一条命令，例如 `console/tests/test_device_auth.py`、`test_extension_sdk.py`、`test_mode_page.py`。

无窗口环境使用随测试提供的 1920×1200 虚拟屏幕，避免默认 800×800 屏幕限制大窗口布局测试。

本轮实际结果与未验收项见 [验证记录](../docs/verification-sync-20261226.md)。源码测试、模拟事件、真实设备连接和实体按键触发分别记录。

构建应用 wheel（仍需根目录协议与 SDK；不是独立安装包）：

```bash
console/.venv/bin/python -m pip wheel --no-deps --wheel-dir dist ./console
```

原生脚本要求上面的 `console/.venv` 布局，并安装 `nuitka` 和 `ordered-set`、`zstandard`。macOS 还需 Apple 命令行编译工具；Windows 需本机 C 编译环境，生成 Setup EXE 还需 Inno Setup：

```bash
console/.venv/bin/python -m pip install "Nuitka==4.2.1" ordered-set zstandard
sh console/deploy/build_macos.sh
```

```powershell
console/.venv/Scripts/python.exe -m pip install "Nuitka==4.2.1" ordered-set zstandard
powershell -ExecutionPolicy Bypass -File console/deploy/build_windows.ps1 -SkipInstaller
```

脚本只清理本工程 `build/macos`、`dist/macos` 或对应 Windows 输出目录。生成 Community 包，保留生产认证策略；不需要官方签名密钥。macOS 使用 ad-hoc 签名，不等同于 Apple 公证。脚本存在不代表本轮完成了该平台安装版验收；本次 Release 不附新 DMG/EXE。

## 主要入口

| 用途 | 路径 |
|---|---|
| 应用启动 | `src/controller_config/app.py` |
| 页面与编辑器 | `src/controller_config/views/` |
| 状态与配置事务 | `src/controller_config/viewmodels/main.py` |
| USB/BLE 传输与认证 | `src/controller_config/transport/`、`src/controller_config/protocol/` |
| 本地扩展运行 | `src/controller_config/extensions/`、`src/controller_config/extension_runner.py` |
| 字体适配 | `src/controller_config/digital_font.py` |
| 协议打包 | `tools/stage_protocol_resources.py` |

原创代码采用根目录 [非商业许可](../LICENSING.md)，第三方依赖保持原许可，维护按 [Best Effort](../SUPPORT.md)。
