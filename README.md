# LocalAI Qwen4 35B — 发布目录

本仓库包含 Agent、Web UI、启动/停止脚本与运行说明。CUDA llama-server 运行文件、模型权重和旧项目归档均不包含在仓库中。

## 首次准备

1. 安装 Python 3.11 或更新版本。
2. 在本目录打开终端，执行 `python -m pip install -r requirements-web.txt`。
3. 准备兼容的 Windows CUDA llama.cpp 构建，并解压到 `tools\llama-qwen4-cuda\`，确保目录中存在 `llama-server.exe` 及其依赖 DLL。
4. 将两个 Qwen4-35B-A3B UD-IQ4_XS GGUF 分片放到 `models\Qwen4-35B-A3B-GGUF\UD-IQ4_XS\`，首片文件名需为 `Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf`。
5. 双击 `start_all.bat` 启动模型与 Web UI；或双击 `start_web_ui.bat` 只启动 Web UI。

模型参数：`-ngl 99 -ncmoe 41 -fa on -ctk q8_0 -ctv q8_0 -c 49152 -np 1 -ot per_layer_token_embd=CPU`。模型服务监听 `127.0.0.1:8080`，Web UI 为 `http://127.0.0.1:3000`。workspace 为本目录。

`stop_agent.bat` 会识别本地 Web UI 与 Qwen llama-server 进程；必要时由 Windows 请求 UAC。仓库未携带模型权重或 llama.cpp 运行文件，均需单独提供。
