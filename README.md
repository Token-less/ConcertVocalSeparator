# AI 演唱会歌声分离 V1.0

拍演唱会时，自己的跟唱声盖过了台上的歌手？选一段合唱，试听分离出的两路人声，选中歌手那一路，软件会把它与伴奏重新混合，尽量减弱跟唱声。

## 功能特色

- 从电脑批量导入音视频，或在同一可信局域网内用手机扫码上传。
- 在波形上标记需要处理的片段，其余部分保留原声。
- 同一组演唱者只需选一次歌手，软件会按音色匹配其他片段和素材。
- 默认使用 CAM++ 匹配音色，也可按需下载或删除 ECAPA-TDNN 和 WavLM。
- 可单独提取人声和伴奏，也可批量导出音频或保留原画面的视频。

## Windows 安装

**安装包（64 位）** 运行 Setup，按提示完成安装后双击桌面快捷方式。安装包内置 CPU 环境，安装时需联网下载 MelBand 模型（约 435 MiB）。

**源码安装** 准备 64 位 Python 3.12 或 3.13（含 Python Launcher）、Git、Node.js 22.12+、FFmpeg 和 FFprobe。双击 `install.cmd` 安装，完成后双击 `start.cmd` 启动。

两种方式均需要 Microsoft Edge WebView2 运行时。

## GPU 加速

默认使用 CPU。打开「推理环境」，可选择以下方式启用 GPU 加速。

- **下载安装**　选择对应显卡环境，点击「下载安装并启用」。支持 NVIDIA，AMD 和 Intel 为实验性支持。
- **复用已有环境**　选择软件自动检测到的 PyTorch 环境，或手动填写可信的 `python.exe` 路径，点击「验证并启用」。

确认切换并通过验证后，新任务会使用所选环境。随时可以切回 CPU。

## 使用步骤

1. 导入音视频，选择「分离歌唱人声」。只需要人声或伴奏时，选「仅分离人声与伴奏」。
2. 点击波形定位，按空格试听。在起点和终点各按一次 **M**，或点击「标记整段」。合唱用紫色「分离歌唱人声」，只想留下伴奏用红色「仅保留伴奏」。点 **×** 可取消标记。
3. 点击「开始处理」。双人分离完成后，试听两路人声，在歌手那一路点击「保留此人声」。
4. 试听混音，勾选要导出的素材，选择音频或视频。视频保留原画面，替换音轨后导出为 MKV。

建议先试一小段合唱。两人声音重叠时可能有串音，歌手独唱的部分可以不标记。

## 许可证

项目代码采用 [MIT](LICENSE)。第三方模型的来源和许可见[第三方模型声明](THIRD_PARTY_NOTICES.md)。MelBand 和 UNMIXX 的再分发授权尚未确认。

## 模型来源

- [MelBand](https://github.com/kijai/ComfyUI-MelBandRoFormer)
- [UNMIXX](https://github.com/jihoojung0106/unmixx)
- [CAM++ / ECAPA-TDNN](https://github.com/modelscope/3D-Speaker)
- [WavLM](https://huggingface.co/microsoft/wavlm-base-plus-sv)
