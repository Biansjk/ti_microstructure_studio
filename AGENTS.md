公开版维护约定

backend/ 放 Python 服务，frontend/ 放界面，tests/ 放 test_*.py 合成测试。data/ 和 output/ 仅限本地，按需人工清理。禁止提交实验记录、图像、个人路径和凭据。提交前运行 python -m pytest 并核查 git diff --cached。

## 版本管理

两个工作台独立编号。根目录 VERSION 是应用版本的唯一来源，使用 MAJOR.MINOR.PATCH。数据格式版本独立维护。
公开仓库只维护 main，日常修改按功能提交。修复递增 PATCH，新增功能递增 MINOR，1.0.0 后的不兼容变化递增 MAJOR。0.x 阶段的不兼容变化递增 MINOR 并写明迁移方法。
发布前更新 VERSION 和 CHANGELOG.md，记录日期、功能、修复及算法或默认参数变化。运行 python -m pytest -q，检查前端脚本、导出版本、git diff --cached 和 git ls-files。
仅在审核通过的公开副本上为该提交创建 vX.Y.Z 附注标签。经授权推送 main 和对应标签，发布同名 GitHub Release，核对远端提交。已发布标签不移动，修复另发新版本。
