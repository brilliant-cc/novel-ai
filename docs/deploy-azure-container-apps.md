# Azure 部署说明

这个项目更适合部署到 Azure Container Apps，而不是直接丢到静态托管或者 Functions。

原因很简单：

1. 它是一个长期运行的 Python Web 服务，不是一次性函数。
2. 它会持续读写 `vault/` 和 `data/`。
3. 你的 `AppConfig` 默认把 `vault`、`data`、`sessions.json` 都当成本地文件系统路径来使用。

如果只是为了做一个短时演示，也可以上 Azure App Service；但如果你希望它稳定运行并保留写作数据，优先用 `Container Apps + Azure Files`。

## 这套方案的目标结构

容器内：

- 代码放在 `/app`
- 持久化数据挂载到 `/mnt/literary-ai/vault`
- 运行数据挂载到 `/mnt/literary-ai/data`

环境变量：

- `LITERARY_AI_VAULT_DIR=/mnt/literary-ai/vault`
- `LITERARY_AI_DATA_DIR=/mnt/literary-ai/data`
- `LITERARY_AI_APP_PASSWORD=<你自己的访问密码>`
- `LITERARY_AI_AUTH_SECRET=<固定随机串>`
- `LITERARY_AI_PROVIDER`
- `LITERARY_AI_BASE_URL`
- `LITERARY_AI_API_KEY`
- `LITERARY_AI_MODEL`

## 一次性准备

先安装并登录 Azure CLI：

```powershell
az login
az account show
```

建议先选一个资源组，比如：

```powershell
$RESOURCE_GROUP = "rg-literary-ai"
$LOCATION = "eastasia"
$ACR_NAME = "literaryaiacr001"
$ENV_NAME = "acaenv-literary-ai"
$APP_NAME = "literary-ai"
$STORAGE_ACCOUNT = "literaryaistorage01"
$VAULT_SHARE = "vault"
$DATA_SHARE = "data"
```

创建资源组：

```powershell
az group create --name $RESOURCE_GROUP --location $LOCATION
```

## 1. 创建镜像仓库并构建镜像

Azure for Students 当前包含 Azure Container Registry 的免费额度，所以直接用 ACR 最顺手。

创建 ACR：

```powershell
az acr create `
  --resource-group $RESOURCE_GROUP `
  --name $ACR_NAME `
  --sku Standard
```

在仓库根目录执行构建并推送：

```powershell
az acr build `
  --registry $ACR_NAME `
  --image literary-ai:latest `
  .
```

## 2. 创建 Azure Files 持久化存储

这个项目会把聊天状态、草稿、项目对象、profile 等内容写进文件系统，所以必须给它持久化挂载。

创建存储账号：

```powershell
az storage account create `
  --resource-group $RESOURCE_GROUP `
  --name $STORAGE_ACCOUNT `
  --location $LOCATION `
  --sku Standard_LRS
```

拿到账号 key：

```powershell
$STORAGE_KEY = az storage account keys list `
  --resource-group $RESOURCE_GROUP `
  --account-name $STORAGE_ACCOUNT `
  --query "[0].value" `
  --output tsv
```

创建两个文件共享：

```powershell
az storage share-rm create `
  --resource-group $RESOURCE_GROUP `
  --storage-account $STORAGE_ACCOUNT `
  --name $VAULT_SHARE

az storage share-rm create `
  --resource-group $RESOURCE_GROUP `
  --storage-account $STORAGE_ACCOUNT `
  --name $DATA_SHARE
```

## 3. 创建 Container Apps Environment

```powershell
az containerapp env create `
  --name $ENV_NAME `
  --resource-group $RESOURCE_GROUP `
  --location $LOCATION
```

把 Azure Files 挂到这个环境里：

```powershell
az containerapp env storage set `
  --name $ENV_NAME `
  --resource-group $RESOURCE_GROUP `
  --storage-name vaultshare `
  --storage-type AzureFile `
  --azure-file-account-name $STORAGE_ACCOUNT `
  --azure-file-account-key $STORAGE_KEY `
  --azure-file-share-name $VAULT_SHARE `
  --access-mode ReadWrite

az containerapp env storage set `
  --name $ENV_NAME `
  --resource-group $RESOURCE_GROUP `
  --storage-name datashare `
  --storage-type AzureFile `
  --azure-file-account-name $STORAGE_ACCOUNT `
  --azure-file-account-key $STORAGE_KEY `
  --azure-file-share-name $DATA_SHARE `
  --access-mode ReadWrite
```

## 4. 先创建应用，再补挂载

先拉取 ACR 登录服务器地址：

```powershell
$ACR_LOGIN_SERVER = az acr show `
  --name $ACR_NAME `
  --query loginServer `
  --output tsv
```

创建 Container App：

```powershell
az containerapp create `
  --name $APP_NAME `
  --resource-group $RESOURCE_GROUP `
  --environment $ENV_NAME `
  --image "$ACR_LOGIN_SERVER/literary-ai:latest" `
  --target-port 8000 `
  --ingress external `
  --min-replicas 1 `
  --max-replicas 1 `
  --registry-server $ACR_LOGIN_SERVER `
  --env-vars `
    LITERARY_AI_VAULT_DIR=/mnt/literary-ai/vault `
    LITERARY_AI_DATA_DIR=/mnt/literary-ai/data `
    LITERARY_AI_HOST=0.0.0.0 `
    LITERARY_AI_PORT=8000 `
    LITERARY_AI_PROVIDER=mimo `
    LITERARY_AI_BASE_URL=https://token-plan-cn.xiaomimimo.com/v1
```

## 5. 配置 secrets

至少要把下面几个值放进 secrets：

- `LITERARY_AI_API_KEY`
- `LITERARY_AI_APP_PASSWORD`
- `LITERARY_AI_AUTH_SECRET`

示例：

```powershell
az containerapp secret set `
  --name $APP_NAME `
  --resource-group $RESOURCE_GROUP `
  --secrets `
    literary-ai-api-key="<YOUR_API_KEY>" `
    literary-ai-app-password="<YOUR_PASSWORD>" `
    literary-ai-auth-secret="<YOUR_STABLE_RANDOM_SECRET>"
```

然后导出 YAML：

```powershell
az containerapp show `
  --name $APP_NAME `
  --resource-group $RESOURCE_GROUP `
  --output yaml > app.yaml
```

## 6. 修改 `app.yaml`

你需要做两类修改。

第一类：在容器环境变量里把 secrets 引用进去：

```yaml
template:
  containers:
    - name: literary-ai
      env:
        - name: LITERARY_AI_API_KEY
          secretRef: literary-ai-api-key
        - name: LITERARY_AI_APP_PASSWORD
          secretRef: literary-ai-app-password
        - name: LITERARY_AI_AUTH_SECRET
          secretRef: literary-ai-auth-secret
```

第二类：加上两个卷挂载：

```yaml
template:
  containers:
    - name: literary-ai
      volumeMounts:
        - volumeName: vault-volume
          mountPath: /mnt/literary-ai/vault
        - volumeName: data-volume
          mountPath: /mnt/literary-ai/data
  volumes:
    - name: vault-volume
      storageName: vaultshare
      storageType: AzureFile
    - name: data-volume
      storageName: datashare
      storageType: AzureFile
```

然后更新：

```powershell
az containerapp update `
  --name $APP_NAME `
  --resource-group $RESOURCE_GROUP `
  --yaml app.yaml
```

## 7. 如果你要把本地 `vault/` 同步上去

最稳妥的是先本地备份，再上传。

你可以用 Azure Storage Explorer，或者用 `azcopy` 把本地目录上传到 Azure Files。上传目标应该是：

- 本地 `vault/` -> Azure Files 的 `vault` share
- 本地 `data/` -> Azure Files 的 `data` share

注意：

1. `data/` 更像运行态目录，通常不一定要完整迁移。
2. `vault/` 才是你真正长期保留的内容，应该重点迁移和备份。

## 8. 发布后检查

拿到地址：

```powershell
az containerapp show `
  --name $APP_NAME `
  --resource-group $RESOURCE_GROUP `
  --query properties.configuration.ingress.fqdn `
  --output tsv
```

打开：

```text
https://<fqdn>
```

先检查：

1. 首页能否打开。
2. 登录是否正常。
3. 创建项目后，重启 revision 之后数据是否还在。
4. `vault/` 下新建的 markdown 是否确实落到了 Azure Files。

## 9. 这个项目在 Azure 上的几个关键注意点

1. 不要把它部署成无状态静态站点。它不是。
2. 不要只依赖容器本地磁盘。Container Apps 的临时文件系统不能当长期存储。
3. `LITERARY_AI_AUTH_SECRET` 必须固定，否则每次重启 cookie 都会失效。
4. `LITERARY_AI_APP_PASSWORD` 建议必须设置，因为你现在是公网暴露。
5. 如果你后面要接自定义域名，再加 HTTPS 自定义域即可，应用本身不用改。

## 如果只想先做一个最低成本演示

可以走 Azure App Service，但只建议用于轻量 demo，不建议作为正式长期环境。

原因：

1. Azure for Students 官方页当前写明，App Service 免费额度是“最多 10 个 web/API app，1 GB 存储，每天 1 小时”。
2. 你的项目有持续写盘需求，后续还是会回到挂 Azure Storage 的问题。

## 推荐顺序

1. 先用当前仓库里的 `Dockerfile` 在本地跑通容器。
2. 再推到 ACR。
3. 再上 Container Apps。
4. 最后再做 `vault/` 数据迁移和域名绑定。
