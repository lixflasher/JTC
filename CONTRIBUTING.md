# 参与维护

仓库提供 Windows 离线测试配置示例 `examples/windows-tests.yml`。需要在自己的仓库启用 GitHub Actions 时，可将该文件复制到 `.github/workflows/test.yml`。

在 Windows 和 Python 3.13 下执行 python -B -m unittest discover -s tests。默认测试不使用网络、真实 CAD 或你的器件库。每个兼容性修改请加入可分发的最小合成样本。同时覆盖合法输入、边界、故意损坏的输入与回归用例。

- 输入边界在 src/model_source.py。校验实际料号、模型结构和大小。预览、导入、预检要使用同一入口。
- BOM 解析在 src/bom.py 与 src/xlsx_bom.py。新表头应验证冲突、缺号、隐藏行、公式、DNP 和导出后的行号。不得根据位号或备注推测立创编号，不能自动批准模板或额定参数。
- 几何转换在 src/capture_symbol.py、src/probe_0603_pcb.py、src/orthogonal_pads.py 与 src/svg_arcs.py。不可静默忽略未知铜层或替换成近似焊盘。检查网格、物理脚号、钻孔、阻焊、锡膏和单位。
- 发布路径在 src/import_component.py、src/cis.py。先在空白临时目录生成并用 16.6 重新读取。记录实测版本、脚位坐标、孔槽、层和截图审阅结果。缺少实机时请明确标为待验。
- 项目库导出在 src/project_export.py。核对所选符号与全部 PCB 依赖，检查去重、选择失效、库占用、复制中断和回读不一致。禁止复制完整数据库或把项目库与原库做成硬链接。
- 商品页识别在 src/catalog.py。只按数字页号请求国内固定域名，禁用跳转，交叉核对来源与器件身份。仅在用户确认后加入输入框。用合成页面测试缺失和相互矛盾的数据。
- tests/test_setup_cis.py 在临时副本上替换注册表路径和 ODBC 命令，使用模拟数据源验证确认、取消、冲突和完整性。保持测试隔离。实际便携包测试只运行 Setup-CIS.cmd -CheckOnly，确认过程需在独立试装环境中另验。
- 不提交私人配置、登录信息、完整接口响应、原厂文件、客户料号清单、生成库、壁纸或带个人信息的截图。报告可公开的料号、错误码和具体步骤即可。
- 提交发布候选前从全新目录验证打包与解压启动。许可、第三方声明、无历史 DSN 的新机器实测以及用户验收单独记录。
