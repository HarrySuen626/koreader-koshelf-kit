# KOReader + KoShelf 主机书库

Windows 主机保有独立的只增不减藏书，Android / Kindle 用 KOReader 续读。手机、Kindle 互传进度；原生高亮与批注进各自的收件目录；台式机用只读快照累计阅读时长。桌面网页支持主题目录、快捷翻页和独立批注。

## 一次部署

1. 准备 Windows、Python 3.12+、[Syncthing](https://syncthing.net/)、[KOReader](https://github.com/koreader/koreader/releases) 和 [Syncery v1.2.5](https://github.com/d0nizam/syncery.koplugin/releases/tag/v1.2.5)。获取 [KoShelf 2026.10.1 官方发布](https://github.com/paviro/KoShelf/releases/tag/2026.10.1) 对应 Windows 包，校验上游公布的哈希，把 koshelf.exe 及同包依赖放在 app/。仓库不重新分发第三方程序。网页补丁依赖该版本的页面和数据库字段，升级前先测试。
2. 把 config.example.json 复制为 local-config.json，按主机实际情况填写绝对路径。archive_root 必须是新的空目录，且不能和 Books、Calibre 或同步目录相互包含。先用 Windows 安全属性限制归档根目录的访问权限。没有旧书库时，用 Calibre 新建一个空书库，仍要保留生成的 metadata.db。不要把 local-config.json、源书库或归档状态放进 Git。
3. 按 [设备接入](docs/devices.md) 建立同步。先跑 python KoShelf_Archive_Import.py --bootstrap，把 Books 和 Calibre 导入独立归档，检查归档状态文件中的 errors 为 0。复制只读取源目录，设备删书不会删除已归档副本。旧版 KoShelf 的可选列表数据如果已有，可在本地放在 combined-enriched-data/library.sqlite，不是必备。
4. 双击 Reading-Library-Local.cmd（可做桌面快捷方式），打开 http://127.0.0.1:18786 。主题目录与网页批注在这个入口。用参数 test 可验证入口而不抢前台。18767 是本机目录层，18787 是 KoShelf 后端，18768 是 Kindle 辅助索引。不要把这些端口直接暴露给公网。

## 维护和验收

- 先用一本自制测试 EPUB 验证：源目录收书、独立书库能打开、两端切换续读、手机/Kindle 各做一条高亮、阅读统计里产生时长。一台离线时，已有时长不清零。重复导入同一快照不增加时长。
- 「首次记录阅读」取最早可验证的事件；普通打开历史只能作为最近活动证据。累计时长按同一版本合并设备时间区间，重叠只计一次。不是翻页或读完推算。KOReader 先写入本地统计、Syncthing 再传输、主机归档任务再计算。
- 备份归档 Books、Variants、.archive-state 和各设备自己的 docsettings。网页批注数据库在归档状态目录的 Desktop-Notes。恢复时保留目录结构与原版本，先在隔离目录验收。同步文件夹、归档数据与操作日志都有隐私信息，**不上传 GitHub**。
- 这里是可维护的部署模板，不包含真实书库或设备身份。全新的 Windows 机器仍需手动安装上游软件并建立自己的设备配对。模板中的代码和合并逻辑可运行测试；不要把已有生产书库直接当迁移测试环境。
