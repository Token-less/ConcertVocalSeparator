# 第三方模型声明

AI 演唱会歌声分离使用以下模型。项目的 [MIT 许可证](LICENSE) 仅涵盖本项目有权授权的代码。第三方代码及权重各自适用上游条款。列出来源不代表已取得再分发许可。

## MelBand RoFormer

用于分离人声与伴奏。安装包附带 Kijai 的部分推理代码，安装时下载 FP16 权重。

- 来源：[Kijai 的 ComfyUI 节点](https://github.com/kijai/ComfyUI-MelBandRoFormer/tree/92c86854e6654f4aacc97484471af95c98ea16d4)，基于 [KimberleyJensen 的人声分离项目](https://github.com/KimberleyJensen/Mel-Band-Roformer-Vocal-Model)。
- 权重：[ModelScope](https://modelscope.cn/models/Kijai/MelBandRoFormer_comfy) · [Hugging Face](https://huggingface.co/Kijai/MelBandRoFormer_comfy)。
- 许可：所用节点版本的项目配置引用了 LICENSE，但未找到对应的许可正文。该版本代码及上述权重的再分发授权尚未确认。

## UNMIXX

用于分离两路歌声。安装包附带部分推理代码、配置及预训练权重。

- [论文作者](https://arxiv.org/abs/2601.12802)：Jihoo Jung、Ji-Hoon Kim、Doyeop Kwak、Junwon Lee、Juhan Nam、Joon Son Chung。
- 来源：[官方代码与权重](https://github.com/jihoojung0106/unmixx/tree/8e750521b5942f4717656cac86a23cf0bd90dea5)。
- 许可：未找到该版本代码和权重的明确再分发许可。

## CAM++

默认音色匹配模型。安装包附带 ONNX 格式的权重。

- 原模型：[3D-Speaker 团队](https://github.com/modelscope/3D-Speaker) · [CAM++ 模型页](https://www.modelscope.cn/models/iic/speech_campplus_sv_zh_en_16k-common_advanced)。
- ONNX 文件：[k2-fsa / sherpa-onnx 发布页](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models)中的 3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx。
- 许可：原模型标注 [Apache License 2.0](Apache-2.0.txt)。未确认该 ONNX 转换文件是否另有附加条款。

## ECAPA-TDNN

可选音色匹配模型，按需下载代码和权重。

- 来源：3D-Speaker 团队的 [模型代码](https://github.com/modelscope/3D-Speaker/blob/main/speakerlab/models/ecapa_tdnn/ECAPA_TDNN.py) 与 [ModelScope 权重](https://www.modelscope.cn/models/iic/speech_ecapa-tdnn_sv_zh-cn_3dspeaker_16k)。
- Copyright 3D-Speaker (https://github.com/alibaba-damo-academy/3D-Speaker). All Rights Reserved.
- 许可：[Apache License 2.0](Apache-2.0.txt)。

## WavLM Base Plus SV

可选音色匹配模型，按需下载配置和权重。

- 来源：Microsoft 发布的 [WavLM-Base-Plus for Speaker Verification](https://huggingface.co/microsoft/wavlm-base-plus-sv)。
- 许可：模型卡指向 [Microsoft UniSpeech 许可正文](https://github.com/microsoft/UniSpeech/blob/main/LICENSE)，即 [署名相同方式共享 3.0 未本地化版本（CC BY-SA 3.0）](https://creativecommons.org/licenses/by-sa/3.0/)。
