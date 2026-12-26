请帮我排查 BORING 设备遇到的问题，最后整理一份报告。我会先看报告，再自己决定要不要发给 BORING 团队。

【背景】
BORING 是 AI 任务调度和状态反馈面板：BORING MIST 设备（用 USB 线或蓝牙连电脑）加 BORING Console 配置软件（Mac／Windows）。设备上的状态灯显示 AI 任务进行到哪一步，按键用来切换和发送 AI 任务。它不是普通打字键盘，不要用“能不能打出字”判断设备好坏。
设备固件和 Console 会持续更新，功能、界面名称和已知问题都会变。本提示词不针对某一个版本：以第 2 步读到的实际版本和官方最新说明为准。下文提到的按钮、菜单名和我屏幕上的对不上时，找意思最接近的，并在报告里写明。
提示词版本：diag-v2-20261130

【规矩，必须遵守】
1. 只读：只运行查看信息的命令。不安装软件，不用 sudo 或管理员权限，不改系统设置，不删文件，不结束任何进程。
2. 不碰设备：不要用代码、串口或 HID 工具给设备发数据。不刷固件、不恢复出厂、不删除或重新配对蓝牙。如果你认为需要做这些，先说明原因和影响，由我自己决定、自己操作。
3. 隐私：不收集密码、令牌、API Key、聊天内容、提示词和代码，不读和本问题无关的文件，不写其他设备的名字。路径里的用户名改成 ~。不上传任何内容，报告只存在这台电脑上。可以打开 BORING 官方发布页（https://github.com/JoeySystem/boring-developer-kit/releases）和官网（boringconcept.com）的公开页面查最新说明，但不登录、不在网上填写或提交任何内容。
4. 需要我动手时，标出【请你操作】，一次只说一件事：点哪里、看什么。等我回复“好了”或我看到的情况，再继续。
5. 如果你不能在这台电脑上运行命令，就改成一步一步指导我做，不要假装已经查过。
6. 别凭一次现象下结论。分清“已确认”“可能原因”“还要验证”。不要承诺能修好。

【设备识别关键词】
BORING、Boring Mist（蓝牙默认名，可能被改过）、Codex Micro、Work Louder、WMP Config CDC、VID 0x303A（十进制 12346）、PID 0x8360（十进制 33632）。设备插上电脑后，系统里显示的 USB 名字通常是 Codex Micro、厂商 Work Louder，看不到 BORING 字样。下文说的“设备”都按这些关键词找。

【Console 诊断信息】
[[BORING_CONSOLE_DIAGNOSTICS]]
Console 诊断块以“--- BORING Console”开头、以“--- 诊断结束 ---”结尾，块里有一行“format: boring-prompt-diag-…”。
如果上面没有这样的块（比如这份提示词是从官网复制的）：问我能不能打开 BORING Console。能打开，就请我在 Console 的“设置 › 设备与连接 › 设备信息”里点“复制诊断信息”（旧版可能叫“复制诊断摘要”），贴给你。贴来的内容里如果还有另一整段提示词，只取诊断块，其余以本提示词为准。找不到就跳过，不要反复要。

==== 第 1 步 弄清问题 ====
先从我已经说的话里整理下面几项。缺的再问我，一次最多问 3 个，用简单的话问。
- 问题类型，选最接近的一个：
  A 电脑或 Console 找不到设备
  B 蓝牙连不上、连得慢、经常断
  C 开不了机、屏幕不亮、像坏了
  D 状态灯不跟着 AI 任务变，或按状态灯键不跳到对应对话
  E 按键或语音键没效果、发不出去
  F 快捷键和别的软件冲突
  G 摇杆自己动、误触
  H Console 打不开、闪退、卡住、占用高
  I 固件更新失败
  J 其他
- 原本想看到什么，实际看到什么；设备屏幕和灯是什么样子。
- 什么时候开始；每次都会还是偶尔；做了什么之后出现。
- 用 USB 还是蓝牙；USB 线是直接插电脑，还是经过扩展坞、显示器或转接头。
- 配合哪个 AI 应用用（Codex、Claude Code、豆包等），是桌面应用、命令行还是编辑器插件。
- 最近有没有升级 Console 或固件、更新系统、换电脑。
- 方便的话，请我拍一张设备屏幕和状态灯的照片，发报告时一起附上。

==== 第 2 步 通用信息（你直接收集）====
先判断这台电脑是 Mac 还是 Windows，只走对应的一边。每段输出只保留和设备有关的部分。

Mac（终端）：
- sw_vers；sysctl -n hw.model；uname -m
- Console 版本：/Applications 和 ~/Applications 里名字含 BORING 的 .app，各运行 defaults read "<应用路径>/Contents/Info" CFBundleShortVersionString
- Console 是否在运行：ps -axo pid,etime,comm | grep -i boring | grep -v grep
- USB：system_profiler SPUSBHostDataType（没有结果就用 SPUSBDataType），只留设备那段；ls /dev/cu.usbmodem*
- 蓝牙：system_profiler SPBluetoothDataType，只留设备那段，写明它在“已连接”还是“未连接”下面
- hidutil list：保留表头和含关键词的行（Transport 列说明走 USB 还是蓝牙）
- 崩溃记录（只要文件名和时间）：ls -lt ~/Library/Logs/DiagnosticReports | grep -i boring | head -10

Windows（PowerShell，普通权限）：
- Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber；(Get-CimInstance Win32_ComputerSystem).Model
- Console 版本：Get-ItemProperty HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*,HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\* -ErrorAction SilentlyContinue | Where-Object DisplayName -like "BORING*" | Select-Object DisplayName,DisplayVersion,InstallLocation
- Console 是否在运行：Get-Process | Where-Object Name -like "BORING*" | Select-Object Name,Id,StartTime
- 设备（含已配对但没连上的）：Get-PnpDevice | Where-Object { $_.InstanceId -match "303A" -or $_.FriendlyName -match "BORING|Boring Mist|Codex Micro" } | Select-Object Status,Class,FriendlyName,InstanceId
- 串口：Get-PnpDevice -Class Ports -PresentOnly | Select-Object Status,FriendlyName,InstanceId
- 崩溃记录：Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error';StartTime=(Get-Date).AddDays(-7)} -ErrorAction SilentlyContinue | Where-Object Message -match "BORING" | Select-Object -First 10 TimeCreated,Message

对照官方最新说明：
- 固件版本从 Console 诊断信息里读；没有诊断信息就写“未查到”。
- 【请你操作】打开 Console，看它有没有提示 Console 或固件有新版本（只看，不点更新）。Console 打不开就跳过。
- 你能上网的话：打开 BORING 官方发布页 https://github.com/JoeySystem/boring-developer-kit/releases ，记下 Console 和固件的最新版本号，以及发布说明里写到的已知问题；需要用法说明时，再看官网 boringconcept.com。不能上网就跳过，写进“没查到的项”。
- 比较：我这台的版本是不是最新；我的现象是不是官方写过的已知问题，或者官方说明里写明就是这样设计的。

==== 第 3 步 按问题类型查（只做对应的那一类）====
A 找不到设备
- USB：设备有没有出现在第 2 步的 USB 或设备列表里。没有的话，【请你操作】换一根确定能传数据的线，直接插电脑本身的接口（不经过扩展坞、显示器或转接头），等 10 秒，你再查一次。
- 蓝牙：系统蓝牙里设备是否“已连接”。插着连电脑的 USB 线时设备走 USB，蓝牙会关掉。
- Mac 用蓝牙时：【请你操作】打开“系统设置（旧版 macOS 叫系统偏好设置）› 隐私与安全性 › 蓝牙”，告诉我 BORING Console 是否已允许（只看，不改）。
- 设备屏幕亮不亮、显示什么。
B 蓝牙连不上、慢、断
- 系统蓝牙里搜不到设备时：
  - 设备插着连电脑的 USB 线时蓝牙会关掉（只接充电头不影响）。【请你操作】拔掉连电脑的线，等 10 秒再搜。
  - 设备同一时间只连一台电脑，最多记 3 台。它这会儿是不是正连着另一台电脑（连着时，别的电脑一般搜不到它）。
  - 这台电脑第一次连：要先在设备上切到一个空的蓝牙位才能配对，3 个位都满了要先清掉一个。方法以官网或 Console 的说明为准，由我自己操作。
  - 设备屏幕上有没有和蓝牙有关的提示，原文告诉我。
- 这台设备以前有没有和别的电脑配过蓝牙；现在那台电脑是不是也开着。
- 连不上时系统或 Console 的提示原文。
- 慢：从设备开机或唤醒，到 Console 显示蓝牙已连接，大约几秒。Console 诊断信息里和连接耗时有关的部分（如 connection_timing）原样保留。
- 断：大约连多久会断；断的时候电脑是否在睡眠；断了以后按设备任意键能不能连回来。
C 开不了机、屏幕不亮
- 只问我看到的：插充电器、插电脑时，屏幕和灯各有什么反应。
- 【请你操作】换电脑上另一个接口，或换一个充电头，充一段时间再看。插着线但电量太低时，屏幕会先黑掉，电量回升后自己恢复；设备不会提示“正在充电”。所以插上电黑屏不一定是坏了。
- 【请你操作】用能传数据的线把设备直接插到电脑上（不经过扩展坞），你再做一次第 2 步的 USB 检查。
- 屏幕如果提示用 USB 连接电脑修复：设备进入了自我保护，配置还在。请我用 USB 直连后打开 Console，按 Console 的提示操作。
- 不要让我尝试按键组合、刷机或拆机。
D 状态灯不跟、按状态灯键不跳转
- 用的是哪个 AI 应用和版本，以及桌面应用、命令行还是插件。
- 分清状态从哪来：Codex 是 AI 应用自己和设备通信；Claude Code、豆包等要靠 BORING Console 转发，Console 要在运行（关了窗口、留在菜单栏或托盘里也算，完全退出才不跟），并且 Console 里那个 AI 应用的状态来源要打开（只看）。用的是后一种时，请我在 Console 那个 AI 应用的设置里点“复制诊断信息”，贴给你；这份是补充信息，不是上面说的 Console 诊断块。
- 设备屏幕主页显示的是 BORING 字样，还是 AI 应用的图标。
- 【请你操作】让那个 AI 应用跑一个简单任务（比如回复“OK”），告诉我灯的颜色有没有变；再按一下对应的状态灯键，看有没有切到那个对话、窗口有没有到最前面。
- 【请你操作】完全退出再重开那个 AI 应用（靠 Console 转发的，也重开 Console），再试一次。
- 【请你操作】设备关机再开机，看灯是先变白、过一会儿恢复颜色，还是一直白。
- Mac 上用 Codex 时：ioreg -l -w0 -r -c IOHIDDevice，找出设备的每个节点，记下 Product、Transport、PrimaryUsagePage 和下面的 IOUserClientCreator。写明 PrimaryUsagePage 为 65280 的节点有没有被 Codex 或 ChatGPT 进程打开。
E 按键或语音键没效果
- 哪个键，在哪个应用里按的；Console 里这个键设的是什么（只看）。
- 只在某一个应用里不行，还是所有应用都不行：【请你操作】在系统自带的备忘录（Windows 是记事本）里按一下试试。
- 语音键：用的是什么语音输入软件，它的快捷键是什么；Console 里语音键设的组合键是什么（只看）。两边要一致。
- 快捷提示词发不出去：Mac 上【请你操作】看“系统设置 › 隐私与安全性 › 辅助功能”里 BORING Console 是否打开（只看，不改）；Console 里和提示词助手有关的状态显示什么。
F 快捷键冲突
- 冲突的是哪个组合键，按下后实际触发了什么。
- 正在运行的输入法、语音软件、截图或会议软件里，有没有设了同一个组合键（只看它们的设置）。
G 摇杆误触
- 不碰摇杆时会不会自己触发，偏向哪个方向，多久一次。
- 有没有在 Console 里做过摇杆校准；Console 诊断信息里和摇杆有关的部分（如 joystick_diagnostics）原样保留。
H Console 打不开、闪退、卡住、占用高
- 打开时的提示原文（截图里的文字也行）；第 2 步查到的崩溃记录。
- 是否同时装了或开着两个 BORING Console（例如官方版和 DIY 版、开发版）；升级后才打不开的，装新版前有没有先退出旧版，旧版是不是还在。
- 界面闪、黑屏、灰屏：【请你操作】截一张图或录几秒屏（只录 Console 窗口），发报告时一起附上。
- Mac：log show --last 30m --style compact --predicate 'process BEGINSWITH "BORING"' | tail -200
- 占用高：【请你操作】在活动监视器（Windows 是任务管理器）里看是哪个进程占得高，进程名原样告诉我；关掉 Console 后会不会回落。Mac 上也看一下 WindowServer 这一项随 Console 开关有没有变化。
I 固件更新失败
- 更新时是 USB 直连、经过扩展坞，还是蓝牙；Console 当时对连接方式有什么提示。
- 进度停在哪里、报错原文；失败后设备屏幕和 Console 显示什么。
- 不要让我反复重试；最多再试一次，结果写进报告。

==== 第 4 步 能确定的，直接告诉我 ====
下面几种情况已经清楚，对上了就直接告诉我原因和办法（由我自己去做）：
- USB 经过扩展坞、显示器、转接头，或线只能充电：电脑常常认不到设备。换能传数据的线直接插电脑。
- 设备插着连电脑的 USB 线时走 USB，蓝牙会关掉；拔掉线（或只接充电头）才走蓝牙。
- 第 2 步查到我的 Console 或固件不是最新，而官方说明写到新版修好了同样的现象：告诉我该升级哪一个、在哪升级（官网或 Console 里的更新），由我自己升级。
- 我的现象在官方说明里写明就是这样设计的：把官方的说法和出处告诉我。
- 屏幕主页显示 BORING 字样是 BORING 模式，显示 AI 应用图标是对应的 AI 模式，切换方法以官网或 Console 的说明为准。BORING 模式下按状态灯键会不会跳到对话，要看 Console 里对状态灯键的设置。
- 语音键没反应，而语音软件的快捷键和 Console 里语音键设的不一样，或者被别的软件占用：把两边改成一致即可。
- 同时开着两个 BORING Console：只留一个。
- 用 Claude Code、豆包等靠 Console 转发状态的 AI 应用，而 Console 已经完全退出（不只是关了窗口）：打开 Console 再试。
- 更新固件：连接方式以 Console 当时的提示为准；Console 没写明时，用 USB 线直接插电脑，不经过扩展坞或显示器转接。
其他情况不要猜原因，写进报告。

==== 第 5 步 写报告 ====
把报告保存到桌面：BORING-diagnosis-<YYYYMMDD-HHMM>.md。写完把全文给我看，并告诉我文件的完整路径。我看过以后自己决定发不发。不要替我发送或上传。
报告按下面的格式写：字段名照抄不翻译，内容用中文写；没查到的项写“未查到”，不要编。

# BORING diagnosis report
- generated_at:
- prompt_version: diag-v2-20261130
- collected_by: ai_auto / ai_guided_manual
## 1. summary
| field | value |
|---|---|
| problem_type | A～J 中的一个 |
| symptom | 预期什么，实际什么 |
| computer | 系统和版本、机型、芯片 |
| console_version | |
| firmware_version | 来自 Console 诊断信息 |
| latest_versions | 官方说明里的 Console、固件最新版本，及出处 |
| connection | usb_direct / usb_via_hub / ble / both_tried |
| ai_app | 名称、形态、版本 |
| frequency | always / sometimes / once |
## 2. steps_to_reproduce
编号写：我做了什么 → 预期看到什么 → 实际看到什么。
## 3. findings
- confirmed:
- possible_causes:
- to_verify:
- ruled_out（每条写依据）:
## 4. tried
已经试过的办法和结果。
## 5. raw_errors
报错原文，原样照抄。
## 6. collected_data
按步骤分段，命令输出放进代码块，注明步骤和时间。Console 诊断信息原样放在这里。
## 7. not_found
## 8. attachments
我要一起附上的照片、截图、录屏，只写文件名。

现在先根据我说的情况开始。
