# SideFeed

自动同步第三方 GitHub Releases 的 iOS 应用聚合源，兼容 AltStore Classic、SideStore 和 LiveContainer 的 AltStore 源格式。

**订阅地址：** `https://pycnocline.github.io/sidefeed/source.json`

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

GitHub Actions 每小时第 7、37 分钟检查更新，修改配置或手动运行工作流时也会执行。GitHub 的计划任务可能延迟。上游资产 ID、大小、更新时间与摘要不变时，不重复下载 IPA；仅当生成文件变化时才提交。单个上游失败时，保留已有记录，其他应用继续更新，并在 Actions 中报告异常。

程序读取 IPA 的 Info.plist 与 Mach-O 签名，生成真实 Bundle ID、版本、构建号、最低系统版本、权限声明及 SHA-256；无法解析时不伪造元数据。历史版本保留上游原始下载链接，上游若删除文件，历史下载链接可能失效。图标优先从 IPA 中提取标准 PNG；若仅有资产目录或特殊 iOS 图像编码，则使用上游头像，也可手动指定 `iconURL`。

## 本地运行

需要 Python 3.10+，不依赖第三方 Python 包。可选 `GH_TOKEN` 用于提高 GitHub API 限额。

```sh
python3 -m unittest discover -s tests -v
python3 scripts/sync.py
```

`source.json`、`state.json` 及生成图标由脚本维护；应用清单只需修改 `config.json`。不上传或重新分发 IPA，也不提供签名服务。

## 兼容性

软件源格式兼容不意味着所有 IPA 均可在 LiveContainer 中运行；安装、签名、系统版本及权限兼容性仍取决于客户端与应用本身。
