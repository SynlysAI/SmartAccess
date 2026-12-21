# SmartAccess 打包与发布流程

本文记录把 develop 上的代码打成安装包、发布到 GitHub Release 的完整流程。仓库没有 CI，打包和发布都在本机手工完成。

```text
develop 就绪（版本号已升、测试通过）
   │
   ├─ 1. build.bat 打包 ──────────► dist/SmartAccess-vX.Y.Z.zip
   │                                dist/SmartAccess-Setup-vX.Y.Z.exe
   │
   ├─ 2. 验证产物（zip 结构 + 启动冒烟）
   │
   ├─ 3. develop 合并到 main 并推送
   │
   ├─ 4. 在 main 的合并提交上打 tag vX.Y.Z 并推送
   │
   └─ 5. gh release 创建 Release、上传 zip 与 Setup exe
            │
            └─ 所有站端「检查更新」即可看到新版本并自动更新
```

**发布即全量推送**：应用内置的更新器读取 GitHub 的「最新正式 Release」，Release 一旦发布（非草稿、非预发布），所有低版本的站端下次检查更新就会收到提示。所以第 2 步不能省。

## 1. 前置条件

| 项 | 要求 |
| --- | --- |
| 系统 | Windows，在仓库根目录操作 |
| Python 环境 | 仓库内的 `.venv`（`build.bat` 默认用它） |
| 打包工具 | Nuitka 已装在 `.venv`：`pip install nuitka ordered-set zstandard` |
| 运行库 | `cv2`、`paddle`、`paddleocr` 必须装在 `.venv`，脚本会把这三个包整目录拷进产物 |
| C 编译器 | 首次构建 Nuitka 会自动下载 MinGW（脚本带了 `--assume-yes-for-downloads`），缓存在 `%LOCALAPPDATA%\Nuitka\Nuitka\Cache\downloads`，之后离线可用 |
| 磁盘 | 构建中间目录加 `dist/` 预留 3 GB 以上 |
| GitHub CLI | `gh auth login` 已登录，对仓库有写权限（`gh api repos/SynlysAI/SmartAccess --jq .permissions`） |

打包前**关闭正在运行的 SmartAccess**，尤其是从 `dist/` 里运行的实例：Nuitka 写 `run_desktop.exe` 时文件被占用会直接失败（根目录的 `nuitka-crash-report.xml` 就是 2026-11-18 这样留下的）。

## 2. 版本号

版本号只有一个来源：`src/smartaccess/__init__.py` 的 `__version__`。

- `pyproject.toml` 用 hatch 从它动态读取；
- 界面左下角显示的版本、更新器的版本比较、安装包文件名 `SmartAccess-vX.Y.Z.zip` 都来自它；
- 读取命令：`python scripts/read_version.py`。

按语义化版本在**合入 develop 时**升好：

| 变更 | 规则 | 示例 |
| --- | --- | --- |
| 破坏性变更或大规模重构 | 升主版本号 | 1.0.0 → 2.0.0 |
| 向下兼容的新功能 | 升次版本号 | 1.3.1 → 1.4.0 |
| 缺陷修复或小幅调整 | 升补丁号 | 1.4.1 → 1.4.2 |

打包时不再改版本号：`build.bat` 读到什么就打什么名字的包。

## 3. 打包

前置：Node.js 18+（构建 Web 前端）、Inno Setup 6（生成安装包，https://jrsoftware.org/isdl.php ；未安装时跳过安装包，zip 照常产出）。

```powershell
# 目录模式（默认，推荐）：产物是一个目录，启动快
.\build.bat

# 单文件模式：一个 exe，启动时要自解压，较慢；不生成安装包
.\build.bat --onefile
```

`build.bat` 依次做这些事：

1. `npm install`（首次）+ `npm run build` 构建 Web 前端到 `frontend/dist/`；
2. 用 `.venv` 的 Python 运行 Nuitka standalone 构建 `run_desktop.py`：
   `--enable-plugin=pyqt6`、`--include-package=smartaccess`、`--include-package=pydantic/fastapi/pika`、
   `--include-data-dir=resource`、`--include-data-dir=frontend/dist=frontend_dist`、`--windows-icon-from-ico=resource/icon.ico`、`--windows-console-mode=disable`，
   并用 `--nofollow-import-to` 排除 `cv2`、`paddle`、`paddleocr`（改由下一步整目录拷贝）；
3. 拷入 `.envexample`（便携版用户照它建 `.env`）；
4. 把 `.venv/Lib/site-packages` 下的 `cv2`、`paddle`、`paddleocr` 整目录拷进产物；
5. 调 `scripts/package_release.py` 把产物目录压成带 `SmartAccess/` 顶层目录的 zip；
6. 调 Inno Setup 编译 `installer/smartaccess.iss`，生成安装包。

产物：

| 路径 | 说明 |
| --- | --- |
| `dist/run_desktop.dist/` | 未压缩的程序目录 |
| `dist/SmartAccess-Setup-vX.Y.Z.exe` | 安装包：装到 `Program Files\SmartAccess`，桌面/开始菜单快捷方式，静默安装加 `/S`；v2.0.0 起也是自动更新源 |
| `dist/SmartAccess-vX.Y.Z.zip` | 便携包；v2.0.0 之前的旧版更新器仍从它自动升级（两个产物都要上传到 Release） |

安装版的用户数据（`.env` 与 `workspace/`）在安装目录下，首次启动自动从模板创建 `.env`；卸载时询问是否一并删除，升级覆盖只替换程序文件。安装目录不可写时自动回退到 `%LOCALAPPDATA%\SmartAccess\`。升级安装前会先结束正在运行的实例。

参考数据（v1.4.2，2026-12-08）：耗时约 7 分钟，zip 244.9 MB、4528 个文件。v2.0.0 起多了 `frontend_dist/`（约 600 KB）。

脚本结尾有 `pause`。手工在终端里跑没问题；让自动化工具跑时把标准输入接空，否则会停在「请按任意键继续」：

```powershell
cmd /c build.bat < nul
```

脚本最后打印的 `Elapsed` 时长计算有误（显示 `00:00:02` 之类），以它同时打印的 `Start time`、`End time` 为准。

## 4. 发布前验证

### 4.1 安装包结构

zip 是便携包，也是旧版更新器（v2.0.0 之前的站端）的升级源，发布前核对一遍：

- zip 能完整解开（`zipfile.testzip()` 返回 `None`）；
- 所有条目都在 `SmartAccess/` 这一层目录下——更新器遇到不以此开头的条目会报「更新包结构不正确」；
- 必需文件齐全：`SmartAccess/run_desktop.exe`、`SmartAccess/.envexample`、`SmartAccess/resource/`、`SmartAccess/frontend_dist/index.html`。

顺手和上一个版本的 zip 对比文件清单，确认只有预期的新增、没有意外缺失：

```powershell
python -c "import zipfile; n=set(zipfile.ZipFile(r'dist\SmartAccess-v2.0.0.zip').namelist()); o=set(zipfile.ZipFile(r'dist\SmartAccess-v1.6.2.zip').namelist()); print(len(n-o), sorted(n-o)[:10]); print(len(o-n), sorted(o-n)[:10])"
```

### 4.2 安装包冒烟

运行 `dist/SmartAccess-Setup-vX.Y.Z.exe` 安装（或静默安装 `SmartAccess-Setup-vX.Y.Z.exe /S`），然后从桌面快捷方式启动：

- 十几秒后窗口出现、左上角显示 `SmartAccess` 与版本号、界面有响应，说明打包没有缺依赖；
- 首次启动后安装目录下出现 `.env` 与 `workspace/`；直接进入主界面，配置了 `SPECLABOS_BASE_URL` 时左下角显示「登录」，登录后显示用户名，未登录时发布设备/工作流会被拦截；
- 「缩到托盘」能隐藏并在托盘还原；关闭窗口（X）弹出退出确认；
- 卸载时询问是否删除用户数据。

便携版（zip 解压到临时目录运行 `SmartAccess/run_desktop.exe`）数据放在程序目录下，同样要能启动。

本次改动的页面最好在打包产物上再点一遍，源码环境跑通不代表打包产物一定正常。

## 5. 合并到 main 与打 tag

`main` 是发布分支，历史上的做法是每次发版把 develop 整体合进去一次，**发布 tag 打在 main 的这次合并提交上**。功能分支先合入 develop（`git switch develop` → `git merge --ff-only feature/xxx` → 推送），再按下述步骤合入 main：

```powershell
git switch main
git merge --no-ff develop -m "Merge branch 'develop'"
git push origin main

git tag -a vX.Y.Z -m "vX.Y.Z：<一句中文主题>"
git push origin vX.Y.Z
```

- 合并消息沿用惯例 `Merge branch 'develop'`，与历史上 main 的合并提交一致；
- 合并后确认 `src/smartaccess/__init__.py` 的版本号正确，再推送；
- 合并后 main 的文件与 develop 一致（历史上 main 没有独有改动），安装包用哪一边打出来都一样。

历史上的发布 tag（v1.2.0 ~ v1.2.3、v1.3.0、v1.3.1、v1.4.2）都打在 main 的合并提交上。v1.4.0、v1.4.1 是打在 develop 提交上、没有发过安装包的 tag，保留不删。

## 6. 发布 Release

标题就是 tag 名；正文是「一行中文主题 + 要点列表」，与提交消息同一个风格。中文说明写进 UTF-8 文件用 `--notes-file` 传，不要直接写在命令行参数里（Git Bash 下中文参数会被转成 GBK）。

```powershell
gh release create vX.Y.Z "dist\SmartAccess-Setup-vX.Y.Z.exe" "dist\SmartAccess-vX.Y.Z.zip" --title "vX.Y.Z" --notes-file release-notes.md --verify-tag
```

- 两个附件都要传：v2.0.0 起的更新器只认 `SmartAccess-Setup-v*.exe`；v2.0.0 之前的站端仍按 zip 自动升级，缺了 zip 它们会提示更新包缺失；
- `--verify-tag`：远端没有这个 tag 时直接报错，避免 GitHub 自动建一个指向错误提交的 tag；
- 两个附件合计约 500 MB，视网络需要几分钟；
- 不要加 `--draft` 或 `--prerelease`：草稿和预发布不会被「最新正式 Release」接口返回，站端收不到更新。

发布后核对：

```powershell
# 最新正式 Release 是否就是刚发的版本，附件大小、sha256 是否与本地一致
gh api repos/SynlysAI/SmartAccess/releases/latest --jq ".tag_name, (.assets[] | \"\(.name) \(.size) \(.digest)\")"
Get-FileHash dist\SmartAccess-vX.Y.Z.zip -Algorithm SHA256

# 用更新器自己的代码看站端会拿到什么
python -c "from smartaccess.desktop.shell.updater import fetch_latest_release, is_newer_version; a=fetch_latest_release(); print(a.name, a.version, is_newer_version(a.version, '1.3.1'))"
```

## 7. 发布后：站端自动更新

更新器在 `src/smartaccess/desktop/shell/updater.py`，行为如下：

1. 程序启动后在后台请求 `https://api.github.com/repos/SynlysAI/SmartAccess/releases/latest`，取第一个名字匹配 `SmartAccess-Setup-v*.exe` 的附件（设置页「检查更新」也可手动触发）；检查失败静默跳过；
2. 附件版本高于当前 `__version__` 时顶部横幅提醒（设置入口带红点），提供「自动更新」和「手动下载」；
3. 下载到 `%TEMP%\SmartAccessUpdates\`，边下边算 sha256，与 GitHub 给出的附件摘要不一致就取消；下载在后台线程进行，顶部横幅与「关于与更新」页通过 `/api/updates/progress` 轮询显示百分比、已下载/总大小与进度条；
4. 自动更新只在 Inno Setup 安装版可用——程序目录名为 `SmartAccess`，且里面有 `run_desktop.exe` 和卸载器 `unins000.exe`。便携 zip 解压出来的目录同名但没有卸载器，和源码运行一样只提供手动下载；
5. 生成 `%TEMP%\SmartAccessUpdates\apply-update.bat`，以无窗口方式运行（不弹黑色命令行窗口），等主程序退出后以 `/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS` 运行新安装包：显示 Inno Setup 安装向导的进度条但不需要任何点击，装完自动关闭；由 Inno Setup 沿用原安装目录覆盖升级（`.env` 与 `workspace` 不在安装器文件清单里，原样保留），完成后重新启动程序。

由此带来的几件事：

- **Release 必须同时带 zip 和 Setup exe**：v2.0.0 之前的站端更新器找的是 `SmartAccess-v*.zip`，缺了它们就升不上来；
- **回退**：把 Release 删掉或改成草稿，「最新正式 Release」会退回上一个版本，但已经更新到新版本的站端不会降级。有问题时的做法是修好后发一个更高版本；
- **发布说明的读者**：站端用户在 GitHub 页面和群里看到的就是 Release 正文，写他们能看懂的变化；
- **首次安装**：首次启动会在安装目录下自动创建 `.env`（从 `.envexample` 复制），到「系统设置」页填写即可，`SMARTACCESS_DEVICE_ID` 每台电脑唯一；自动更新只替换程序文件，用户数据不受影响。面向用户的说明参考 `docs/用户群更新说明-v1.2.2.md` 的格式（下载地址、本次更新、首次安装）。
- **从 v1.x 升级到 v2.0.0**：数据位置不变（安装目录下的 `.env` 与 `workspace/`），覆盖安装后原有配置与锚点、工作流直接可用。

## 8. 同步更新的文档

发版时一并处理，别留到以后：

| 文档 | 要做的事 |
| --- | --- |
| `docs/CHANGELOG.zh-CN.md` | 把顶部「未发布」段落改成「`## 日期 vX.Y.Z`」，并补齐这版全部变化 |
| `README.md` | 新功能或大改时更新功能说明 |
| 飞书操作说明（[SmartAccess 完整功能使用说明](https://gcnpf55d0gns.feishu.cn/wiki/QzunwAUNLi6gc7kSA2JcciLvnke)） | 开头的「完整软件包」附件换成新 zip；「最新更新」高亮块与下面的更新条目整体替换成本版的（只保留当前版本）；下载地址改到新版本；再核对本版改动涉及的章节（2026-12-09 更新到 v1.4.2，涉及 2.1、6.12、第 9 章、第 12 章、13.11、15.5） |
| `docs/用户群更新说明-vX.Y.Z.md` | 需要通知用户群时按 v1.2.2 那份的格式写（下载地址、操作说明链接、本次更新、升级方式、首次安装） |

## 9. 常见问题

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| Nuitka 报 `PermissionError ... run_desktop.exe`，根目录出现 `nuitka-crash-report.xml` | 有 SmartAccess 正从 `dist/` 运行，exe 被占用 | 关掉程序重新打包 |
| 自动化执行 `build.bat` 一直不动 | 结尾的 `pause` 在等按键 | 标准输入接空：`cmd /c build.bat < nul` |
| 后台任务里提示找不到 `build.bat` | 工作目录不是仓库根目录 | 用绝对路径调用 |
| Release 正文中文乱码 | 中文写在了命令行参数里 | 写进 UTF-8 文件，用 `--notes-file` |
| 站端点「检查更新」提示暂无可更新版本 | Release 是草稿或预发布，或附件名不是 `SmartAccess-Setup-v*.exe` | 改成正式发布，核对附件名 |
| 站端只有「手动下载」 | 不是安装版（源码运行、便携 zip 目录，或安装目录里没有 `unins000.exe`） | 用安装包安装 |
| 打印的 `Elapsed` 明显不对 | `build.bat` 里的时长计算写错了 | 看 `Start time` / `End time` |

## 10. 快速清单

- [ ] `__version__` 已升、全量测试没有新增失败
- [ ] SmartAccess 已关闭
- [ ] `build.bat` 成功，`dist/SmartAccess-vX.Y.Z.zip` 与 `dist/SmartAccess-Setup-vX.Y.Z.exe` 已生成
- [ ] zip 自检通过、顶层是 `SmartAccess/`、必需文件齐全、与上一版对比无意外缺失
- [ ] 解压后启动冒烟通过，本次改动在产物上点过；安装包升级（`/SILENT`，显示进度条、无需点击）在产物上验过
- [ ] `git switch main` → `git merge --no-ff develop -m "Merge branch 'develop'"` → 推送 main
- [ ] 在 main 的合并提交上 `git tag -a vX.Y.Z` → 推送 tag
- [ ] `gh release create vX.Y.Z <Setup exe> <zip> ... --notes-file ... --verify-tag`
- [ ] `releases/latest` 指向新版本，附件 sha256 与本地一致，更新器代码实测能取到
- [ ] `CHANGELOG.zh-CN.md` 的「未发布」已改成版本段落
- [ ] 飞书操作说明的软件包附件、「最新更新」与下载地址已换成本版
- [ ] 切回 develop
