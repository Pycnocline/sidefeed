# SideFeed

自动同步第三方 GitHub Releases 的 iOS IPA 聚合源，兼容 AltStore Classic、SideStore 和 LiveContainer 的 AltStore 源格式。

**默认订阅（自动加速）：** `https://pycnocline.github.io/sidefeed/source.json`

**直连备用订阅：** `https://pycnocline.github.io/sidefeed/direct.json`（二选一订阅，避免重复条目）

[访问 SideFeed](https://pycnocline.github.io/sidefeed/) · [查看同步状态](https://github.com/Pycnocline/sidefeed/actions/workflows/sync.yml)

## 收录应用

编辑 [config.json](config.json) 的 `apps` 数组。每个条目对应一个 IPA 发布渠道。

```json
{
  "repository": "owner/repo",
  "asset": "Example-*.ipa",
  "channel": "stable"
}
```

- `repository`：公开 GitHub 仓库，使用 `owner/repo` 格式。
- `asset`：IPA 文件名或 glob，默认 `*.ipa`。如果最新匹配版本中包含多个匹配 IPA，请缩小范围以避免选择错误的构建。
- `channel`：`stable`（默认，仅正式版本）、`prerelease`（仅预发布）、`all`（两者）。
- `name`、`developerName`、`description`、`iconURL` 等可选字段用于覆盖显示元数据。默认从上游仓库及 IPA 提取。
- `historyLimit`：每个应用保留的已同步版本数量，默认 5。不会批量下载所有历史版本。

## 自动同步

GitHub Actions 每小时第 7、37 分钟检查更新，修改配置或手动运行工作流时也会执行。GitHub 的计划任务可能延迟。上游资产 ID、大小、更新时间与摘要不变时，不重复下载 IPA 以解析元数据；仅当生成文件变化时才提交。单个上游失败时，保留已有记录，其他应用继续更新，并在 Actions 中报告异常。

程序读取 IPA 的 Info.plist 与 Mach-O 签名，生成真实 Bundle ID、版本、构建号、最低系统版本、权限声明及 SHA-256；无法解析时不伪造元数据。历史版本保留上游原始下载链接，上游若删除文件，历史下载链接可能失效。图标优先从 IPA 中提取标准 PNG；若仅有资产目录或特殊 iOS 图像编码，则使用上游头像，也可手动指定 `iconURL`。

## 下载线路

默认订阅保持原有地址及标识。每个版本独立选择 `config.json` 中列出的第三方加速服务（gh-proxy.com、ghfast.top、ghproxy.net），不托管或修改安装包。

- 首次选择时，检查 HTTP 206、Content-Range、文件头尾及大小，按探测耗时排序；完整下载并核对官方 IPA 的 SHA-256 后才采用候选线路。
- 每 30 分钟复检已选线路的头尾指纹，健康线路保持不变，失败时重新选择；每 7 天重新完整校验一次。每个历史版本也独立处理。
- 所有候选均失败时，自动恢复该版本的 GitHub 原始下载地址。直连备用订阅始终使用原始链接。
- 软件源只支持每个版本一个下载地址，无法在客户端单次下载失败时自动切换。定时测试在 GitHub Actions 运行环境中执行，不代表用户网络中的速度或可用性。
- 第三方代理可能限流、停运或返回不同内容。自动校验只能证明测试时的文件一致；支持 SHA-256 校验的客户端应保留校验，直连备用源不经过第三方代理。不发送私有仓库 URL、凭据或令牌给加速服务。

## 本地运行

需要 Python 3.10+，不依赖第三方 Python 包。可选 `GH_TOKEN` 用于提高 GitHub API 限额。

```sh
python3 -m unittest discover -s tests -v
python3 scripts/sync.py
```

`source.json`、`direct.json`、`state.json`、`mirrors.json` 及生成图标由脚本维护；应用清单只需修改 `config.json`。不上传或重新分发 IPA，也不提供签名服务。

## 前端维护

前端使用 React 与项目共用的 Pycnocline UI v0.6.4（锁定具体 Git 提交）。依赖通过授权的开发环境安装，使用设计系统自带的 Screen、List、Notice、Toast、Skeleton 等组件与设计令牌。

```sh
cd frontend
npm ci
npm run lint
npm run build
npx playwright install chromium
npm run test:ui
```

如果开发机已有 Chromium，可通过 `CHROMIUM_PATH` 指定浏览器可执行文件。构建后的 `site/` 是 GitHub Pages 所需的静态发布资源，随前端源码更新一起提交。私有 UI 仓库的源码与开发依赖不进入 SideFeed；公开同步工作流只使用已构建的站点，不需要私有仓库凭据。应用清单与版本更新由 Python 同步脚本维护，不需要重新构建前端。

## 兼容性

软件源格式兼容不意味着所有 IPA 均可在 LiveContainer 中运行；安装、签名、系统版本及权限兼容性仍取决于客户端与应用本身。
