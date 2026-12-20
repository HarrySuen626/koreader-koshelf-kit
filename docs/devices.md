# 新增 Android、Kindle 或其他 KOReader 设备

## 进度、批注和时长分别配置

| 数据 | 设备端 | 主机端 |
|---|---|---|
| 书 | KOReader Books，使用自己已有的 Books 文件夹策略 | local-config.json 的 books_source；归档只增 |
| 续读进度 | Syncery，hash 模式，推荐「询问是否跳页」；所有设备使用同一版本的书 | 仓库目录 Progress-Relay；与主机配对，不要求设备彼此直连 |
| 原生批注 / 高亮 | 各设备的 docsettings 或原生 .sdr。把元数据保存到单独的主机收件箱，不双向覆盖 | Android 对应 note_inboxes.Phone；Kindle 对应 note_inboxes.Kindle |
| 累计时长 | KOReader 内置统计开启；本仓库的插件按稳定设备 ID 导出 | 同一个 Progress-Relay；台式机自动合并，不新增同步文件夹 |

1. 用各设备自己的 Syncthing 安装与配对流程，扫描或填写本机 ID，不复制其他设备的 Syncthing 配置、证书或私钥。续读专用文件夹 ID 可取 koreader-progress-private-v1；共享给主机，Android 和 Kindle 路径都指向各自 KOReader 数据目录的 settings/syncery/synceryhash，类型保持收发。主机路径用仓库的 Progress-Relay，不放书、批注或数据库。
2. 复制 devices/readingstatsrelay.koplugin 到设备的 KOReader plugins/。将 readingstatsrelay_device.example.lua 复制为 readingstatsrelay_device.lua，填写唯一的 ASCII ID（例如 phone、kindle、tablet-2；只用小写字母、数字、连字符）。**一台设备一个 ID，不能复用在线设备的 ID**。将相同 ID 和显示名加入主机 local-config.json 的 stats_devices，例如 "tablet-2": "平板"。
3. 在各端现有 .stignore 的兜底忽略规则前，加入该端允许的快照。主机允许所有已注册设备的快照，每台设备只允许自己的。保留原有 !**/syncery-progress.json 规则及其他规则。模板见 config/；不要覆盖现有忽略文件。重开 KOReader，阅读一小段并退回文件浏览器，验证 reading-stats-<ID>-v1.tsv 先在设备生成，再到主机。台式机保留最后一次成功的统计；设备没联网时不会刷新。
4. 加入新的设备后，**进度和时长可按上面的方式新增**。网页按来源独立展示原生批注的现有实现是 Android + Kindle 两路索引。第三台若要有独立的批注来源栏，先单独建仅上传的收件目录并备份，再扩展主机索引；不要把多台设备的同名 sidecar 汇入同一目录。Android 与 Kindle 读完状态仍来自原生记录，不能用时长推断。

## 不更新时

先看 KOReader 内置统计有没有写盘；再看插件、设备端 TSV、Syncthing 连接和主机 TSV，最后看托盘导入和网页。Windows 上可用 python scripts/doctor.py 检查目录与配置（只读）。两端分开的时长文件不与 Syncery 进度合写。进度 JSON 若出现冲突，先备份并验证两份文件，再按设备条目合并；不要点整份覆盖，也不要用页码大小判断哪条较新。
