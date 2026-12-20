# 练歌房

Windows x64 本地练唱工具。用自己的歌曲练习，跟着原唱和逐字歌词唱，再逐渐调小原唱，观察自己的音高是否跟得上目标旋律。

## 下载和启动

1. 在 [最新版本](https://github.com/Ferdinand-pw/Singer/releases/latest) 下载 [Singer-Windows-1.zip](https://github.com/Ferdinand-pw/Singer/releases/latest/download/Singer-Windows-1.zip) 和 [Singer-Windows-2.zip](https://github.com/Ferdinand-pw/Singer/releases/latest/download/Singer-Windows-2.zip)，放在同一目录，保留文件名。GitHub 自动提供的 Source code 压缩包只包含源码。
2. 只解压 **Singer-Windows-1.zip**。建议解压到可写的短路径，并在下载完成后为解压留出至少 6 GB 可用空间。
3. 进入「练歌房」目录，双击 **开始练唱.bat**。首次启动会自动校验并解压第二个 ZIP。如果找不到它，请把第二个 ZIP 移到启动文件旁边。完成后可移走两个 ZIP，整个「练歌房」文件夹可以离线使用。
4. 戴上耳机，选择麦克风，导入文件或文件夹，点选歌曲。首次分离人声、分析旋律和识别歌词需要一些时间，处理结果保存在本地。

支持 MP3、FLAC、WAV、M4A 等音频和常见视频的音轨。建议在 Windows 10 或 11 的 64 位电脑上使用。本包自带 Python、PyTorch、CUDA 运行库、FFmpeg 和两个主要模型。显卡加速需要兼容的 NVIDIA 显卡和驱动。无可用显卡时使用 CPU，首次处理会慢一些。

## 怎么练

- 想跟着原唱学时，打开「原唱」并拖动音量滑块。伴奏、原唱和目标音高会一起升降调。
- 白线是当前位置，绿色曲线是目标音高，橙色是自己唱的音高。亮绿色下划线表示当前字。
- 暂停后可改调、切歌、重新导入或切换练习与录音模式。
- 默认练习只测音高。点「保存」才会写入录音文件，详见 [使用说明](使用说明.txt)。
- 优先使用同名 LRC 或内嵌同步歌词。自动识别针对中文，可能存在错字、漏句和时间偏差。

歌曲和录音留在本机。耳机原唱不会直接写入混音，使用扬声器时麦克风可能收到外放声。移动或删除目录前请备份「我的录音」。

## 源码和打包

应用代码在 `ktv_app/`，启动入口为 `app.py`。此仓库不存储运行环境、模型、音频或私人数据。

开发时先按上方步骤完成首次启动，关闭程序，将本仓库 `ktv_app/` 下的 Python 文件复制到解压后的同名目录，保留已解压的模型和运行库，再双击启动。

发布脚本需要上一版的两个 Windows ZIP 和 [msvc-runtime 14.51.36231 的 CPython 3.12 Windows x64 wheel](https://pypi.org/project/msvc-runtime/14.51.36231/#files)。将两个可信的发行文件原样放到 D:\build\previous。下例在仓库根目录执行，使用 Python 3.12。

```powershell
py -3.12 tools/build_release.py D:\build\previous D:\build\release D:\build\msvc_runtime-14.51.36231-cp312-cp312-win_amd64.whl
```

脚本使用底包的运行库、模型和 FFmpeg，重新放入仓库中的应用、说明及启动脚本。请使用空输出目录。发布前应从新包独立解压验证。两个 ZIP 和 SHA256SUMS.txt 作为同一版本的 Release 附件上传。

## 许可说明

本项目的原创代码暂未指定开源许可证。第三方组件遵循各自的许可条款，相关信息见 [THIRD_PARTY.md](THIRD_PARTY.md)。
