# AgentMemory 本地模型

## bge-small-zh-v1.5（FP32，未量化）

- 目录：`Models\bge-small-zh-v1.5\model\`
- 来源：`Xenova/bge-small-zh-v1.5` ONNX 转换版（上游 `BAAI/bge-small-zh-v1.5`），revision `75c43b069aac4d136ba6bc1122f995fedcfd2781`
- 分发包：`dsh-onnx-models` v0.8.0 → `local-bge-small-zh.tar.gz`（55,429,321 字节，SHA-256 `f836d8f7582af479900a23175fa68a2a79a4fbca0d26316e7c07b260d6a63beb`，已核验）
- 解包后的六个模型文件已逐一核对 `manifest.json` 的 SHA-256，其中 `onnx/model.onnx` 94,851,877 字节，SHA-256 `69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a`
- 许可：MIT（见包内 `LICENSE-MIT-BGE.txt`）
- 用法：512 维、CLS 池化、L2 归一化，ONNX Runtime CPU；长文本按 token 分块（480/64），块级 max-sim 检索；文档均值向量用于关系图谱
- 原始压缩包保留在 `Models\_downloads\local-bge-small-zh.tar.gz`，重装可解压到 `Models\bge-small-zh-v1.5\model\`

运行依赖见 `Services\requirements-embedding.txt`。模型或依赖缺失时 `Services\memory.py` 自动退回本地哈希向量。
