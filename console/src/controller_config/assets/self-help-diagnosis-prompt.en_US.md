Please help me troubleshoot a problem with my BORING device, and finish with a report. I will read the report first and then decide myself whether to send it to the BORING team.

[Background]
BORING is an AI task dispatch and status feedback panel: the BORING MIST device (connected to the computer by USB cable or Bluetooth) plus the BORING Console configuration app (Mac / Windows). The status lights on the device show how far each AI task has got, and the keys switch between and send AI tasks. It is not an ordinary typing keyboard, so do not judge whether the device works by whether it can type text.
The device firmware and Console are updated regularly, so features, on-screen names and known issues change. This prompt is not tied to any one version: go by the actual versions you read in step 2 and the latest official information. When a button or menu name below does not match what I see, use the closest one and say so in the report.
Prompt version: diag-v2-20261130

[Rules, must follow]
1. Read only: run only commands that look at information. Do not install software, do not use sudo or administrator rights, do not change system settings, do not delete files, do not end any process.
2. Do not touch the device: do not send data to the device with code, serial or HID tools. Do not flash firmware, factory reset, or remove or re-pair Bluetooth. If you think one of these is needed, explain why and what it affects; I will decide and do it myself.
3. Privacy: do not collect passwords, tokens, API keys, chat content, prompts or code; do not read files unrelated to this problem; do not write down the names of other devices. Replace the user name in paths with ~. Do not upload anything; the report stays on this computer only. You may open the public BORING releases page (https://github.com/JoeySystem/boring-developer-kit/releases) and public pages of the BORING website (boringconcept.com) to check the latest information, but do not sign in, fill in or submit anything online.
4. When you need me to do something, mark it [Your turn] and ask for one thing at a time: where to click, what to look at. Wait for me to reply "done" or tell you what I see before you continue.
5. If you cannot run commands on this computer, guide me step by step instead. Do not pretend you have checked something.
6. Do not draw conclusions from a single observation. Keep "confirmed", "possible cause" and "still to verify" apart. Do not promise a fix.

[Device keywords]
BORING, Boring Mist (default Bluetooth name, may have been renamed), Codex Micro, Work Louder, WMP Config CDC, VID 0x303A (decimal 12346), PID 0x8360 (decimal 33632). Once plugged into a computer, the system usually shows the USB name Codex Micro and the maker Work Louder, without the word BORING. "The device" below means whatever matches these keywords.

[Console diagnostics]
[[BORING_CONSOLE_DIAGNOSTICS]]
A Console diagnostics block starts with "--- BORING Console", ends with "--- 诊断结束 ---", and contains a line "format: boring-prompt-diag-…".
If there is no such block above (for example, this prompt was copied from the website): ask me whether I can open BORING Console. If I can, ask me to click "Copy diagnostics" under "Settings › Device & connection › Device info" in Console (older versions may call it "Copy diagnostic summary") and paste it to you. If what I paste also contains another whole prompt, take only the diagnostics block and follow this prompt for everything else. If I cannot find it, skip this and do not keep asking.

==== Step 1 Understand the problem ====
First pull the items below out of what I have already said. Ask me only for what is missing, at most 3 questions at a time, in simple words.
- Problem type, pick the closest one:
  A The computer or Console can't find the device
  B Bluetooth won't connect, connects slowly, or keeps dropping
  C Won't turn on, screen stays dark, seems broken
  D Status lights don't follow the AI task, or pressing a status light key doesn't jump to that conversation
  E A key or the voice key does nothing, or can't send
  F A shortcut clashes with another app
  G The joystick moves by itself or triggers by mistake
  H Console won't open, crashes, freezes, or uses a lot of resources
  I Firmware update failed
  J Something else
- What I expected to see, and what I actually see; what the device screen and lights look like.
- When it started; every time or now and then; what I did right before it happened.
- USB or Bluetooth; whether the USB cable goes straight into the computer or through a dock, monitor or adapter.
- Which AI app I use it with (Codex, Claude Code, Doubao, etc.), and whether it is the desktop app, the command line or an editor extension.
- Whether I recently updated Console or the firmware, updated the operating system, or changed computers.
- If convenient, ask me to take a photo of the device screen and status lights to attach when I send the report.

==== Step 2 General information (collect it yourself) ====
First work out whether this computer is a Mac or Windows, and follow only that side. Keep only the device-related parts of each output.

Mac (Terminal):
- sw_vers; sysctl -n hw.model; uname -m
- Console version: for each .app with BORING in its name in /Applications and ~/Applications, run defaults read "<app path>/Contents/Info" CFBundleShortVersionString
- Whether Console is running: ps -axo pid,etime,comm | grep -i boring | grep -v grep
- USB: system_profiler SPUSBHostDataType (use SPUSBDataType if that returns nothing), keep only the device section; ls /dev/cu.usbmodem*
- Bluetooth: system_profiler SPBluetoothDataType, keep only the device section, and say whether it is listed under "Connected" or "Not Connected"
- hidutil list: keep the header and the lines that match the keywords (the Transport column shows USB or Bluetooth)
- Crash reports (file names and times only): ls -lt ~/Library/Logs/DiagnosticReports | grep -i boring | head -10

Windows (PowerShell, normal rights):
- Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber; (Get-CimInstance Win32_ComputerSystem).Model
- Console version: Get-ItemProperty HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*,HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\* -ErrorAction SilentlyContinue | Where-Object DisplayName -like "BORING*" | Select-Object DisplayName,DisplayVersion,InstallLocation
- Whether Console is running: Get-Process | Where-Object Name -like "BORING*" | Select-Object Name,Id,StartTime
- Device (including paired but not connected): Get-PnpDevice | Where-Object { $_.InstanceId -match "303A" -or $_.FriendlyName -match "BORING|Boring Mist|Codex Micro" } | Select-Object Status,Class,FriendlyName,InstanceId
- Serial ports: Get-PnpDevice -Class Ports -PresentOnly | Select-Object Status,FriendlyName,InstanceId
- Crash records: Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error';StartTime=(Get-Date).AddDays(-7)} -ErrorAction SilentlyContinue | Where-Object Message -match "BORING" | Select-Object -First 10 TimeCreated,Message

Compare with the latest official information:
- Read the firmware version from the Console diagnostics; without diagnostics, write "Not found".
- [Your turn] Open Console and tell me whether it says a newer Console or firmware is available (just look, do not click update). Skip this if Console won't open.
- If you can go online: open the BORING releases page https://github.com/JoeySystem/boring-developer-kit/releases and note the latest Console and firmware versions and any known issues in the release notes; for usage notes, also look at the website boringconcept.com. If you can't go online, skip this and list it under "not found".
- Compare: is my version the latest; is what I see a known issue the official information mentions, or something it says works that way by design.

==== Step 3 Check by problem type (only the matching one) ====
A Can't find the device
- USB: does the device appear in the USB or device lists from step 2. If not, [Your turn] switch to a cable you know carries data, plug it straight into a port on the computer itself (not through a dock, monitor or adapter), wait 10 seconds, and you check again.
- Bluetooth: is the device "Connected" in the system Bluetooth settings. While a USB cable to the computer is plugged in, the device uses USB and turns Bluetooth off.
- On a Mac using Bluetooth: [Your turn] open "System Settings (System Preferences on older macOS) › Privacy & Security › Bluetooth" and tell me whether BORING Console is allowed (just look, do not change).
- Whether the device screen is on, and what it shows.
B Bluetooth won't connect, slow, drops
- If the device can't be found in the system Bluetooth list:
  - While a USB cable to the computer is plugged in, the device turns Bluetooth off (a charger alone doesn't). [Your turn] Unplug the cable to the computer, wait 10 seconds and search again.
  - The device connects to one computer at a time and remembers up to 3. Is it connected to another computer right now (while it is, other computers usually can't find it).
  - If this computer is connecting for the first time: the device must first be switched to an empty Bluetooth slot before it can pair; if all 3 slots are taken, one must be cleared first. Follow the website or Console for how; I will do it myself.
  - Does the device screen show anything about Bluetooth (tell me the exact words).
- Has this device been paired over Bluetooth with another computer before; is that computer also on now.
- The exact message from the system or Console when it fails to connect.
- Slow: roughly how many seconds from turning on or waking the device until Console shows Bluetooth connected. Keep the connection-timing parts of the Console diagnostics (such as connection_timing) as they are.
- Drops: roughly how long it stays connected before dropping; whether the computer was asleep when it dropped; whether pressing any key on the device reconnects it.
C Won't turn on, screen dark
- Ask only what I see: what the screen and lights do when plugged into a charger, and when plugged into the computer.
- [Your turn] Try another port on the computer, or another charger, let it charge for a while, then look again. When plugged in with a very low battery, the screen goes dark first and comes back by itself once the charge recovers; the device does not show that it is charging. So a dark screen while plugged in does not necessarily mean it is broken.
- [Your turn] Plug the device straight into the computer with a data cable (not through a dock), then you redo the USB check from step 2.
- If the screen says to connect to a computer by USB to repair: the device has gone into self-protection and its settings are still there. Ask me to connect by USB directly, open Console, and follow what Console says.
- Do not ask me to try key combinations, flash firmware or open the device.
D Status lights don't follow, status light key doesn't jump
- Which AI app and version, and whether it is the desktop app, command line or an extension.
- Work out where the status comes from: Codex talks to the device itself; Claude Code, Doubao and others rely on BORING Console to pass the status on, so Console must be running (a closed window that stays in the menu bar or tray still counts; only fully quitting stops it), with that AI app's status source turned on in Console (just look). For the second kind, ask me to click "Copy diagnostics" in that AI app's settings in Console and paste it to you; that is extra information, not the Console diagnostics block mentioned above.
- Whether the device home screen shows the word BORING or the AI app's icon.
- [Your turn] Have that AI app run a simple task (for example, reply "OK") and tell me whether the light colour changes; then press the matching status light key and see whether it switches to that conversation and brings the window to the front.
- [Your turn] Quit that AI app completely and reopen it (if it relies on Console, reopen Console too), then try again.
- [Your turn] Turn the device off and on again, and see whether the lights turn white first and get their colours back after a while, or stay white.
- On a Mac with Codex: ioreg -l -w0 -r -c IOHIDDevice, find every node of the device, and note Product, Transport, PrimaryUsagePage and the IOUserClientCreator entries under it. State whether the node with PrimaryUsagePage 65280 is opened by a Codex or ChatGPT process.
E A key or the voice key does nothing
- Which key, and in which app; what that key is set to in Console (just look).
- Does it fail in one app only, or in every app: [Your turn] try pressing it in the built-in Notes app (Notepad on Windows).
- Voice key: which voice input app, and what its shortcut is; what key combination the voice key is set to in Console (just look). The two must match.
- A quick prompt won't send: on a Mac, [Your turn] check whether BORING Console is turned on under "System Settings › Privacy & Security › Accessibility" (just look, do not change); what Console shows about the prompt helper.
F Shortcut clash
- Which key combination clashes, and what it actually triggers when pressed.
- Whether any running input method, voice app, screenshot tool or meeting app uses the same combination (just look at their settings).
G Joystick false triggers
- Does it trigger by itself when nobody touches the joystick, which direction does it lean, how often.
- Has the joystick been calibrated in Console; keep the joystick parts of the Console diagnostics (such as joystick_diagnostics) as they are.
H Console won't open, crashes, freezes, high usage
- The exact message when opening it (text in a screenshot is fine); the crash records from step 2.
- Whether two BORING Consoles are installed or running at the same time (for example the official build and a DIY or development build); if it stopped opening after an update, whether the old version was quit before installing the new one, and whether the old version is still there.
- Flickering, black or grey screen: [Your turn] take a screenshot or record a few seconds of the screen (Console window only) to attach to the report.
- Mac: log show --last 30m --style compact --predicate 'process BEGINSWITH "BORING"' | tail -200
- High usage: [Your turn] in Activity Monitor (Task Manager on Windows), see which process uses the most and tell me its exact name; does it drop after closing Console. On a Mac, also see whether WindowServer changes as Console is opened and closed.
I Firmware update failed
- Whether the update ran over a direct USB connection, through a dock, or over Bluetooth; what Console said about the connection at the time.
- Where the progress stopped, the exact error; what the device screen and Console show after the failure.
- Do not have me retry again and again; at most one more try, and put the result in the report.

==== Step 4 Tell me directly what is already clear ====
These cases are already understood. If one matches, tell me the cause and the fix directly (I will do it myself):
- USB through a dock, monitor or adapter, or a charge-only cable: the computer often can't see the device. Use a data cable straight into the computer.
- While a USB cable to the computer is plugged in, the device uses USB and turns Bluetooth off; it uses Bluetooth only after the cable is unplugged (or with a charger alone).
- Step 2 shows my Console or firmware is not the latest, and the official information says a newer version fixes the same symptom: tell me which one to update and where (the website or the update in Console); I will update it myself.
- The official information says what I see works that way by design: tell me what it says and where.
- A home screen showing the word BORING means BORING mode; an AI app's icon means that AI app's mode. How to switch is described on the website or in Console. Whether a status light key jumps to the conversation in BORING mode depends on the status light key setting in Console.
- The voice key does nothing, and the voice app's shortcut differs from the voice key combination set in Console, or is taken by another app: make the two match.
- Two BORING Consoles are running at once: keep only one.
- Using Claude Code, Doubao or another AI app whose status Console passes on, and Console has been fully quit (not just its window closed): open Console and try again.
- Updating firmware: follow what Console says about the connection at the time; if Console doesn't say, plug a USB cable straight into the computer, not through a dock or monitor.
For anything else, do not guess the cause; put it in the report.

==== Step 5 Write the report ====
Save the report to the desktop: BORING-diagnosis-<YYYYMMDD-HHMM>.md. When done, show me the full text and tell me the full file path. I will read it and decide myself whether to send it. Do not send or upload it for me.
Use the format below: copy the field names as they are, do not translate them, and write the content in English. Write "Not found" for anything you could not find; do not make things up.

# BORING diagnosis report
- generated_at:
- prompt_version: diag-v2-20261130
- collected_by: ai_auto / ai_guided_manual
## 1. summary
| field | value |
|---|---|
| problem_type | one of A–J |
| symptom | what was expected, what happened |
| computer | OS and version, model, chip |
| console_version | |
| firmware_version | from the Console diagnostics |
| latest_versions | latest Console and firmware versions in the official information, and where |
| connection | usb_direct / usb_via_hub / ble / both_tried |
| ai_app | name, form, version |
| frequency | always / sometimes / once |
## 2. steps_to_reproduce
Numbered: what I did → what I expected → what I actually saw.
## 3. findings
- confirmed:
- possible_causes:
- to_verify:
- ruled_out (with the evidence for each):
## 4. tried
What has already been tried, and the results.
## 5. raw_errors
Error messages, copied exactly.
## 6. collected_data
One section per step, command output in code blocks, with the step and time. Put the Console diagnostics here exactly as they are.
## 7. not_found
## 8. attachments
Photos, screenshots and recordings I will attach; file names only.

Now start from what I have told you.
