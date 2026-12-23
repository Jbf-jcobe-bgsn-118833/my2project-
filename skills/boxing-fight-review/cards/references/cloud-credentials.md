# 云端擦除凭证填写说明（腾讯混元）

> 适用适配器：`cards/scripts/cloud_erase.py`（腾讯混元局部消除 `ImageInpaintingRemoval`）。
> 本文件只写变量名、读取顺序与占位格式，**不含任何真实密钥值**；密钥由本人在本机填写，不进对话、不进仓库、不写日志。

## 1. 读取顺序

适配器按以下顺序取凭证，前者优先、后者回退：

1. 进程环境变量；
2. 本机私有 env 文件 `~/.boxing-skill.env`。

三个变量缺一不可；任一为空即判定缺凭证，适配器返回 `no_credential`、退出码 2，**不发请求、不落盘伪图**，交本地兜底分支。

## 2. 变量清单

| 变量名 | 含义 | 取值来源 |
|---|---|---|
| `TENCENTCLOUD_SECRET_ID` | 腾讯云 API 密钥 ID（SecretId） | 腾讯云控制台 → 访问管理 → API 密钥管理 |
| `TENCENTCLOUD_SECRET_KEY` | 腾讯云 API 密钥（SecretKey） | 同上，仅创建时展示一次，请妥善保存 |
| `TENCENTCLOUD_REGION` | 服务地域（Region） | 以混元生图控制台实际开通地域为准，如 `ap-guangzhou`；取值以官方控制台为准，代码不硬编码 |

## 3. 本机私有 env 文件方式（推荐）

文件位置：`~/.boxing-skill.env`（home 目录，**不在 skill 目录、不在 release 仓内**）。

填写格式（`KEY=VALUE` 或 `export KEY=VALUE` 均可，值可加双引号或单引号，支持 `#` 注释）：

```bash
TENCENTCLOUD_SECRET_ID="your_secret_id"
TENCENTCLOUD_SECRET_KEY="your_secret_key"
TENCENTCLOUD_REGION="ap-guangzhou"
```

> 上面三行是占位符，`your_secret_id` / `your_secret_key` / 地域都需替换为本人实际值；不要把真实值写进 skill 文档、脚本或对外产物。

文件权限设为仅本人可读写（600）：

```bash
chmod 600 ~/.boxing-skill.env
```

## 4. 环境变量方式（可选）

若不使用 env 文件，也可在启动工作台的 shell 环境中导出上述三个变量；适配器优先读进程环境变量。该方式不落地到私有文件，随 shell 会话结束而失效。

## 5. 就位检查（只读，不显示密钥值）

检查时只判断「已设置 / 未设置」，不打印值：

```bash
for v in TENCENTCLOUD_SECRET_ID TENCENTCLOUD_SECRET_KEY TENCENTCLOUD_REGION; do
  [ -n "${!v}" ] && echo "$v: 已设置" || echo "$v: 未设置"
done
ls -l ~/.boxing-skill.env
```

- env 文件不存在、或三变量任一未设置：适配器走缺凭证兜底，不会调用云端；
- 若签名不被云端接受，返回鉴权错误（如 `AuthFailure.SignatureFailure`），先核对 SecretId/SecretKey 与 Region，再重试；不要把报错原文中的凭证信息外传。

## 6. 隐私与上传边界（硬约束）

- SecretId / SecretKey 只在本机读取：不进对话记录、不进 git 仓、不进日志与异常文本、不写入批次产物；
- 只上传**必要裁剪帧**：不传原片整段视频，不传含家长 / 观众正脸的帧；
- 回包结果图必须按 `cleanup-guide.md` 失真清单逐张人工复核，适配器不下视觉结论；命中失真清单的图判废留档，不回灌 `cloud.png`；
- **渠道锁定**：云端擦除只走腾讯混元；阿里 `image-erase-completion`、火山 SeedEdit、平台 `image_edit` 指令型均不接入。未来若重新拍板开放备选链路，其凭证变量与本说明不同，启用前另行登记；
- **最小授权（建议）**：优先使用仅授混元生图局部消除接口权限的子账号密钥，不用主账号全权限密钥；不在该密钥上挂其他云服务权限。现状密钥类型（主账号 / 子账号）在控制台核对，脚本不打印值；
- **训练与留存**：不开训练 opt-in；协议口径为输入不留存、输出 7 天临时留存、境内处理、为服务可向受保密约束的第三方共享；台账 `retention_note` 记此口径，回包本地用完即删；
- **收费前置**：每批上云前先取 1 帧低风险 `send` 帧单帧探测（连通 / 回包 / 费用字段），查询并记录收费状态后报用户、获批次授权再整批送云；优先免费；出现收费提示 / 额度耗尽 / 转后付费迹象停下问用户，不自动扣费。
