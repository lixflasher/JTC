# JTC · 立创器件导入 Cadence 16.6

把立创 C 编号或 BOM 转成 OrCAD Capture CIS 和 Allegro 16.6 可用的库。先核对原理图、PCB 顶视图和规格，再生成 OLB、DRA、PSM、PAD 和独立的个人 CIS 索引。

## 下载 Windows x64 预览版

| 版本 | 适用场景 |
| --- | --- |
| **[标准版（默认，无壁纸）](https://github.com/lixflasher/JTC/releases/download/v0.3.0-preview.5/JTC-win64.zip)** | 三套纯色主题，仓库源码默认构建此版 |
| [壁纸版（可选）](https://github.com/lixflasher/JTC/releases/download/v0.3.0-preview.5/JTC-win64-wallpaper.zip) | 内置星瞳、花田、酸橙，可暂停动画或在外观设置中关闭壁纸 |

两版导入功能相同，任选一个即可。请在[发布页](https://github.com/lixflasher/JTC/releases/tag/v0.3.0-preview.5)核对 SHA256SUMS.txt。两个包都不含 Cadence、许可或预置器件库。请先用空白工程试装，另一台全新环境上的首次数据源注册、按 Z 放件和卸载仍待验证。

**壁纸声明**　壁纸版的图片、视频及场景素材均来源于网络，仅供学习使用，版权归原作者所有。如有侵权，请原作者或权利人通过 [GitHub Issues](https://github.com/lixflasher/JTC/issues) 联系维护者并注明涉及的素材，我们将立即删除。请勿在公开反馈中提交个人证件或联系方式。

## 试用

1. 把 Windows 包完整解压到固定、可写、支持硬链接的本地目录，例如 NTFS 磁盘的 D:\JTC。保留 runtime 目录，不覆盖旧版。双击 JTC.exe，使用 Edge 打开界面。试用 EXE 无需另外安装 Python、Node 或 Excel。详见[使用教程和首次验收清单](使用教程.html)。
2. 先点左侧“环境与库体检”。需要 Capture CIS 和 Allegro 16.6、可用许可与 Windows PowerShell。找不到 CDSROOT 时可指定包含 tools 的安装目录，仅本次运行生效。个人 CIS 还需要 32 位 Jet 4.0、ADOX 和 Access MDB 驱动。若已有同名数据源指向别处，请保留它并从原目录使用个人 CIS。
3. 核对顶部库路径。输入 C25804 点“预检”，对照引脚后点“导入器件”。默认库在 outputs/JLC_CIS。再次提交同一料号应显示复用。只需 OLB 和 PCB 文件可另选空目录，无须配置数据源。
4. 在全新的默认个人库入库成功后，退出日常 Capture，运行 Setup-CIS.cmd。确认路径后按提示输入 JTC 创建当前用户的数据源。已有同名配置不会被覆盖。返回工作台点“打开个人 CIS”，在空白测试工程的原理图页按 Z，展开 JLC_Personal_166 下的 JLC_Parts 选件。Allegro 测试时将目标库的 pcb 目录追加到 psmpath 和 padpath，保留原路径。

程序打不开时，双击 Check-JTC.cmd 核对解压结果。看到 FILES_OK 表示随包清单内的文件内容一致。出现 MISSING、CHANGED 或 UNREADABLE 时，保留原库，重新解压到新目录。脚本只读随包文件，无需 Python。它不会核对来源或测试许可，下载后仍应从可信渠道核对压缩包的 SHA-256。构建版本和明细位于 notices/build.txt、notices/files.sha256。

## 从商城或现有器件库开始

在国内商城商品页复制“商品编号”一行即可。也可单独粘贴 item.szlcsc.com 的数字编号商品页，按回车或点“识别链接”联网核对。查看弹出的料号和型号，点“加入料号”后再预检。网页数字不能直接当作 C 编号。无法识别时仍可复制原商品编号。

只想把项目用到的器件带到另一台电脑时，勾选后点“导出项目库”。核对筛选外的勾选项，在 JTC 库以外选择本地目录。保存整个新子目录，按 P 在 Place Part 中添加唯一的 JTC_*.olb，将随附的 pcb 目录追加到测试环境的 psmpath 和 padpath。parts.csv 列出符号、封装和复核项。项目库是独立快照，不含个人 CIS 数据库，不能代替整库备份。分享前请确认物料资料的授权范围。

## 从 BOM 开始

可粘贴带表头的表格，或点“BOM / TXT”读取 XLSX、CSV、TSV。推荐列为「位号、立创编号、MPN、器件值、封装、额定电压、精度、DNP」。缺少立创编号时，可凭「位号与型号」或「位号、器件值与封装」在现有库中人工补号。明确的丝印可放入“标码”列，普通器件值中的纯数字需自己确认含义。

先在本机检查缺号、冲突和不贴装行。位号可写成 R1-R12、C008~C011，在核对单中搜索 R9 即可定位。预检新料号时逐颗联网，遇限流可稍后继续。仅提交核对通过的新增项，已有件跳过。筛选只改变显示。刷新或更换库之前可导出完整 CSV 核对单。预检不会写入器件库。

入库期间可点“暂停导入”，当前器件结束后暂停。核对路径和待继续的料号，再点“继续导入”。只对当前会话的最近一批有效。网络、服务或运行环境恢复后也可继续。已经完成的器件、需要复核的错误和 CIS 待同步项不会批量重试。

重新打开 JTC 后，点“失败记录”查找最近的料号。每颗显示最近一次原因，展开可看更早记录。“下载异常”可按编号或最近错误码筛选，点“填入下载异常”只会合并当前筛选下的异常料号。重新预检后再决定是否入库。此处不保存 BOM 位号或额定参数，原先按 BOM 操作的批次请重新核对原表。

## 数据与边界

- 模型优先查询 lceda.cn，网络或模型缺失等情况查询 easyeda.com。规格和可选的 3D 预览会访问商城或模型服务，发送请求的料号或模型标识。请在联网前确认公司物料保密要求。
- 国内模型连接中断且备用来源返回匹配的模型后，当前窗口将在 60 秒内优先尝试备用来源。切库或重启即恢复国内优先。缺模型、限流或拒绝访问都不会触发这个优先级变化。两个来源都连不上时暂停后续新下载，已在库内或完成模型预检的器件仍可处理。
- 失败记录存于本机 outputs/diagnostics，保留最近 100 条。核对单、导入结果和体检支持复制脱敏摘要。请先预览内容，默认省略料号。详细诊断目录可能含私人库副本，请勿上传。
- NO_MODEL 时可查商城。只有资料匹配且本库已有符合条件的普通贴片电阻或陶瓷电容，才可手动选用模板。SPLIT 表示同脚多焊盘，支持查看源图，不会合并或改号。
- PINS 提示两端脚号差异，VIA 提示封装含过孔。有源图时请对照手册核对端子、孔槽、开窗和热焊盘。无法确认时不生成近似封装。
- 进度区显示当前步骤和用时。CAD_RUNTIME 时先核对 16.6 安装。工具会为子进程补入对应的 FET 运行库路径，保留系统环境。CAD_TIMEOUT 时检查许可和启动耗时。两类错误都会暂停后续任务。恢复后核对待继续清单，再点“继续导入”。
- LIBRARY_WRITE 表示库被占用或无法写入。提交前已占用会保留当前输入，中途失败则暂停后续料号。检查磁盘和写入权限，等另一批结束，再核对目标库并继续。
- PCB_TOOLS 仅拦下缺少所需组件的新封装。缺少 Altium_Template1.brd 时，必须上临时板核对的封装会停止，普通贴片和已核对的可复用封装可以继续。补齐组件后点“继续导入”。首次创建个人 CIS 会提前核对 Benchacc_Allegro.dbc，已有正确 DBC 时无需该样例。
- Setup-CIS.cmd -CheckOnly 只检查配置条件。SETUP_READY 表示可以继续配置，DSN_CONFLICT 表示同名数据源已存在且不能覆盖。在体检中可单独核对本目录的 MDB、版本化 OLB 和 PCB 关联。
- 图形预检不保证实机放置、连通、工艺或 DRC 通过。多单元、未支持的特殊焊盘及引脚映射冲突会停止转换。请核对厂商资料、极性、钻孔、阻焊与钢网。避免打开 Capture 原生 3D。

## 许可

JTC 自有代码与文档使用 [MIT 许可证](LICENSE)。网图、视频、场景素材及其他第三方内容均不在该授权范围内。Lucide 图标遵循其 [ISC 许可](src/ui/LUCIDE-LICENSE.txt)。离线动效依赖 GSAP 3.15.1（Standard "no charge" license）与 `@rive-app/canvas-single` 2.61.0（MIT），详见 [动效组件许可说明](src/ui/MOTION-LICENSES.txt)。便携包的第三方许可见 notices 目录。Cadence 软件、商城数据、器件模型和规格书的使用与再分发须遵守各自条款。

## 从干净源码验证和构建

建议 Windows x64、Python 3.13。开发运行使用 Python 标准库。以下命令在源码根目录执行。第三条命令会查询在线模型，不会启动 CAD 或写库。

~~~powershell
python -B -m unittest discover -s tests
python -B src/desktop_app.py
python -B scripts/preflight.py C25804 C81598
python -m pip install -r requirements-build.txt
python -B build_windows.py
~~~

构建输出为 dist/JTC。目标目录若已存在会拒绝覆盖。离线重放可用 python -B scripts/preflight.py --samples 目录，目录下的每个 C编号.json 都应为合法的模型响应。历史记录重测需主动执行 python -B scripts/preflight.py --recent，会联网。只读预检退出码 0 表示全部通过，2 表示有失败、跳过或参数无效。

开发者可在装有 Node.js、Playwright 和 Edge 的电脑上运行 node tests/windows_smoke.cjs dist/JTC。它会用 tmp 下的新副本在移除 CDSROOT 的进程中检查 EXE 和浏览器。另加 --native 会使用本机 CDSROOT，联网下载 C81598 并调用 16.6，测试真实生成、重新打开和复用。诊断截图与测试副本只保留在脚本输出的临时目录，确认没有运行中的测试进程后可以清理。此项不创建用户数据源。
