# 第三方组件

本项目的 Windows x64 便携包保留各组件自带的许可文件。第三方程序、模型和库适用各自的许可条款。原始项目及版本信息如下。

| 用途 | 上游 |
| --- | --- |
| Python 3.12、Tk 界面 | https://www.python.org/ |
| PyTorch 2.8.0、TorchAudio 2.8.0、CUDA 12.8 运行库 | https://download.pytorch.org/whl/cu128/ |
| Demucs 4.1.0、HTDemucs 模型 | https://github.com/adefossez/demucs 和 https://huggingface.co/adefossez/HTDemucs |
| 歌词识别 | https://github.com/SYSTRAN/faster-whisper 和 https://huggingface.co/Systran/faster-whisper-small |
| CTranslate2 | https://github.com/OpenNMT/CTranslate2 |
| Swift-F0、ONNX Runtime | https://pypi.org/project/swift-f0/ 和 https://github.com/microsoft/onnxruntime |
| FFmpeg 命令行程序 | https://github.com/BtbN/FFmpeg-Builds ，版本 N-130109-g56e11dfd4e-20261217，源码 https://github.com/FFmpeg/FFmpeg/commit/56e11dfd4e |
| PyAV、SoundDevice、SoundFile | https://github.com/PyAV-Org/PyAV 、 https://python-sounddevice.readthedocs.io/ 和 https://github.com/bastibe/python-soundfile |
| C++ 运行库 | https://pypi.org/project/msvc-runtime/14.51.36231/ |

FFmpeg 许可位于 tools/ffmpeg/LICENSE.txt，Python 和 C++ 运行库相关文件位于 runtime，其他随附声明见 licenses、runtime/Lib/site-packages 和 ktv_app/vendor 下的 LICENSE、NOTICE、METADATA 及 licenses 目录。
