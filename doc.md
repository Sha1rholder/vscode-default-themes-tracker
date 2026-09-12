# VS Code默认主题追踪

每周同步[VS Code默认主题](https://github.com/microsoft/vscode/tree/main/extensions/theme-defaults/themes)，记录主题文件变化并发送GitHub通知

## 同步行为

- 每周一北京时间09:17（UTC 01:17）运行，也可在Actions → Sync VS Code default themes → Run workflow手动运行
- 从`microsoft/vscode`的`main`分支镜像整个主题目录到本仓库`themes/`，包含新增、修改、删除和子目录
- 有变化时由`github-actions[bot]`直接提交默认分支，提交信息包含上游提交SHA；首次同步视为新增文件
- 上游目录缺失、为空或下载失败时停止同步；推送失败时报告失败，不强制覆盖远程分支
- 无变化时不提交、不发送Issue通知；手动与定时运行共用同一并发组，不取消正在运行的同步

## 启用

1. 将本仓库提交并推送到GitHub，确保`.github/workflows/sync.yml`位于仓库默认分支
2. 启用仓库的Actions和Issues，允许workflow使用`GITHUB_TOKEN`写入仓库内容及Issue
3. 确保默认分支的保护规则或ruleset允许GitHub Actions机器人直接推送；只允许通过PR更新的规则会使本流程推送失败
4. 默认通知`@Sha1rholder`；如需更改，在Settings → Secrets and variables → Actions → Variables中添加`SYNC_NOTIFY_USER`，值为不带`@`的GitHub用户名
5. 在[GitHub通知设置](https://github.com/settings/notifications)中为参与和@提及启用所需的站内或邮件通知；接收人需要能访问仓库
6. 首次可手动运行一次，确认`themes/`提交和通知Issue均已产生

仅使用内置`GITHUB_TOKEN`，无需配置PAT、SMTP或Webhook Secret

## 通知

同步成功且有文件变化，或同步job失败时，workflow会在固定Issue“VS Code主题同步通知”中@接收人

- 首次通知创建Issue，后续追加评论；Issue被关闭后会重新打开
- 通过正文固定标记及`github-actions[bot]`作者识别通知Issue，修改标题不会影响复用；不要删除正文中的标记
- 变化通知包含文件清单、上游提交、本仓库提交和本次运行链接
- 失败通知包含失败状态和运行日志链接；通知API调用失败也会使workflow保持失败状态
- 手动取消运行不触发失败通知

实际站内或邮件送达取决于[个人通知设置](https://docs.github.com/en/subscriptions-and-notifications/get-started/configuring-notifications)。Issue服务或通知job本身不可用时无法通过该Issue告警，可另外在GitHub通知设置中开启Actions失败通知

GitHub定时运行可能延迟；公开仓库连续60天无活动时，定时workflow可能自动停用，需要在Actions页面重新启用，参见[定时触发限制](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
