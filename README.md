# Ti-Microstructure Studio · 钛合金显微组织分析工作台

当前应用版本见 [VERSION](VERSION)，历次变化见 [更新日志](CHANGELOG.md)。从 [Releases](https://github.com/Biansjk/ti_microstructure_studio/releases) 下载带标签的源码。

对 SEM/BSE 图像进行等轴 α、二次 α 和 β 相分割，估计面积分数、晶粒尺寸及片层宽度，支持人工修正、分组统计和导出。

## 本地运行

推荐 Python 3.11。在项目根目录运行以下命令。

~~~sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS / Linux 请改用 source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
~~~

默认打开 http://127.0.0.1:8770 。如端口被占用，请以终端输出为准。服务仅供本机使用，按 Ctrl+C 停止。

## 首次分析

仓库不附实验数据。导入文件由本地服务处理，数据和结果保存在 data/ 与 output/，均已排除在版本管理之外。

1. 点击「导入图像」，选择 TIFF、PNG 或 JPEG 图像。
2. 指定组织类型、视场和阶段。请用实际标尺替换示例视场宽度或像素尺寸，按图像设置底部信息栏裁切比例。
3. 对照原图检查分割边界。必要时人工修正，再进行批量统计或导出。

相分割依赖图像衬度和形态假设。自动生成的掩膜属于伪标签，需逐张复核。训练集导出默认归入 train，请按独立视场划分验证集。

## 测试和许可

运行 python -m pytest -q 检查首页、API 和数值序列化。测试无需实验文件。

项目代码采用 [MIT](LICENSE) 许可。随附的 Apache ECharts 5.5.0 保留其[许可证](frontend/vendor/LICENSE)与[版权声明](frontend/vendor/NOTICE)。
