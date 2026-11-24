# Linux 服务器部署

平台可以在具备 Python 3.13、FFmpeg 和 FFprobe 的 Linux 上运行。正式服务使用 systemd 和 Nginx，后端内部端口为 4173，Nginx 默认入口为 8080。服务端运行不需要 Node.js。预编译的 MediaMTX 一体包面向 Linux x86_64 与 ARM64。

## 首次安装

用具备仓库读权限的账号克隆源码，或解压 `smart-city-console-3.2.0-linux.tar.gz`，然后进入项目目录。发布包附带 `MANIFEST.sha256`，在解压后的项目目录执行 `sha256sum -c MANIFEST.sha256` 可校验文件。

```bash
git clone https://github.com/yyn666l/smart-city-console.git
cd smart-city-console
sudo bash scripts/install-linux.sh
```

支持 apt 的系统可由脚本安装依赖。若软件源缺少 Python 3.13，先安装带 venv 和 pip 的 Python 3.13，再用 `--python` 指定系统服务可访问的解释器。系统级解释器可放在 `/usr/local` 或 `/opt`。使用其他软件包管理器时，通过本系统的方式安装 Python 3.13、FFmpeg/FFprobe、Nginx、rsync、curl、CA 证书、账号管理工具和 systemd，再执行：

```bash
sudo bash scripts/install-linux.sh --skip-package-install --python /usr/local/bin/python3.13
```

Nginx 支持 `sites-available/sites-enabled` 与 `conf.d` 两种配置目录。安装时会校验站点是否被 Nginx 加载。脚本适用于首次安装，已有部署按本文的更新程序流程操作。如需修改入口端口和域名，可在首次安装时指定：

```bash
sudo bash scripts/install-linux.sh --http-port 8088 --server-name city.example.com
```

默认访问 `http://服务器IP:8080`。按实际选用的入口端口设置服务器防火墙和云安全组，后端端口 4173 保持绑定回环地址。

### 含 MediaMTX 的一体部署包

将 `smart-city-console-3.2.0-linux-mediamtx.tar.gz` 解压后，在项目目录执行：

```bash
sha256sum -c MANIFEST.sha256
sudo bash scripts/install-linux.sh --media-publish-cidr 192.168.1.0/24
```

将网段替换为手机实际所在的内网或 VPN 网段。网站启动时会一起启动 MediaMTX。手机推流示例为 `rtmp://服务器IP:1935/patrol-01` 或 `srt://服务器IP:8890?streamid=publish:patrol-01`。省略 `--media-publish-cidr` 时仅本机可推流。RTSP 拉流端口 8554 和控制接口端口 9997 仅在服务器本机监听。

MediaMTX 配置位于 `/etc/smart-city-mediamtx.yml`。用 `sudo systemctl status smart-city-console smart-city-mediamtx` 查看状态，用 `sudo journalctl -u smart-city-mediamtx -n 100` 查看日志。在平台的 **采集设备管理 → MediaMTX 接收** 管理推流。

### 无 systemd 的 Linux 环境

开发机或自有进程管理器也可以直接运行服务。先通过系统包管理器安装 Python 3.13、FFmpeg 和 FFprobe。在可写的项目目录执行：

```bash
PYTHON=python3.13 bash scripts/setup.sh
bash scripts/start.sh
```

前台服务默认使用回环地址和 4173 端口，数据默认保存在项目的 `data/` 中。需要从浏览器首次创建管理员时，可通过本机访问或建立 SSH 端口转发。生产环境应将程序、数据目录和系统服务账号权限统一配置。


## 创建首个管理员

在 SSH 终端运行，密码采用隐藏输入，不会放进命令参数或文档：

```bash
sudo -u smartcity /opt/smart-city-console/.venv/bin/python \
  /opt/smart-city-console/scripts/create-admin.py \
  --data-dir /var/lib/smart-city-console --username admin
```

密码至少 10 位。已存在账号时脚本拒绝覆盖。首次网页初始化只允许服务器本机访问；通过 Nginx 从远端打开的新系统，应先执行这个终端命令，再使用网页登录。恢复已有业务数据时沿用原账号，无需重新初始化。

## 路径与日常维护

| 内容 | 位置 |
| --- | --- |
| 程序和独立 Python 环境 | `/opt/smart-city-console` |
| 数据库、加密密钥、上传与证据 | `/var/lib/smart-city-console` |
| 服务环境配置 | `/etc/smart-city-console.env` |
| systemd 服务 | `/etc/systemd/system/smart-city-console.service` |
| Nginx 站点 | `/etc/nginx/sites-available/smart-city-console` 或 `/etc/nginx/conf.d/smart-city-console.conf` |

```bash
sudo systemctl status smart-city-console --no-pager
sudo journalctl -u smart-city-console -n 100 --no-pager
sudo systemctl restart smart-city-console
curl -fsS http://127.0.0.1:4173/api/health
sudo nginx -t
```

systemd 采用专用 `smartcity` 用户、自动重启和开机自启动。使用单个应用进程；视频转码、识别任务和上报队列由该进程统一管理，不要自行添加多个 Uvicorn workers。上传视频/模型上限为 1 GiB，照片上限为 20 MiB。识别任务最多同时执行 2 个。并行预览的容量需按实际服务器、视频分辨率和网络情况验收。

## HTTPS

公网登录前，将域名解析到服务器，并在 Nginx 上配置该域名的 TLS 证书或使用已有的 HTTPS 网关。可使用单位现有网关；反向代理须保留原始 Host，并正确传递 X-Forwarded-Proto。

在本机 Nginx 直接终止 TLS 时，将站点的 `listen` 改为 `443 ssl`，设置证书路径：

```nginx
listen 443 ssl;
server_name city.example.com;
ssl_certificate /etc/letsencrypt/live/city.example.com/fullchain.pem;
ssl_certificate_key /etc/letsencrypt/live/city.example.com/privkey.pem;
```

以上路径须替换为真实已签发证书。随后设置 Secure 会话 Cookie 并重启：

```bash
sudo sed -i 's/^URBAN_HTTPS=.*/URBAN_HTTPS=1/' /etc/smart-city-console.env
sudo nginx -t
sudo systemctl reload nginx
sudo systemctl restart smart-city-console
```

仅设置 `URBAN_HTTPS=1` 不会生成证书；在 HTTP 地址下浏览器也不会发送 Secure Cookie，应在 HTTPS 入口可用后启用。

## 从这台 Windows 电脑迁移数据

示例中的 `business-data-backup.zip` 是从原平台另行导出的业务备份，包含账号密码哈希、配置、加密密钥、上传、模型和证据，应由管理员保管，不要放入网页静态目录。

先安装程序；随后停止服务，恢复到新的子目录，保留旧数据：

```bash
sudo systemctl stop smart-city-console
sudo /opt/smart-city-console/.venv/bin/python /opt/smart-city-console/scripts/restore.py \
  ~/business-data-backup.zip /var/lib/smart-city-console/restored
sudo chown -R smartcity:smartcity /var/lib/smart-city-console/restored
sudo sed -i 's|^URBAN_DATA_DIR=.*|URBAN_DATA_DIR=/var/lib/smart-city-console/restored|' /etc/smart-city-console.env
sudo systemctl start smart-city-console
```

`restored` 必须不存在或为空；再次恢复时换一个新目录。恢复会撤销旧登录会话；原账号、主题、设备和事件保留。数据目录须放在 `/var/lib/smart-city-console` 内，以符合 systemd 写入范围。

## 后续备份

也可在系统设置下载 ZIP。终端备份命令示例：

```bash
sudo install -d -m 0700 /var/backups/smart-city-console
sudo /opt/smart-city-console/.venv/bin/python /opt/smart-city-console/scripts/backup.py \
  --data-dir /var/lib/smart-city-console \
  --output /var/backups/smart-city-console/backup-$(date +%Y%m%d-%H%M%S).zip
```

迁移后把 `--data-dir` 改为 `/var/lib/smart-city-console/restored`。不要丢失 `secret.key`，否则无法解密视频地址和 API 密钥。

## 更新程序

先备份业务数据和 `/etc/smart-city-console.env`，停止服务。将新交付包解压到临时目录后，只同步程序文件：

```bash
sudo systemctl stop smart-city-console
sudo rsync -a --exclude=.venv --exclude=data --exclude=test-data --exclude=qa \
  --exclude=.git --exclude=node_modules --exclude=__pycache__ \
  /新版本解压目录/smart-city-console/ /opt/smart-city-console/
sudo bash /opt/smart-city-console/scripts/setup.sh
sudo systemctl start smart-city-console
curl -fsS http://127.0.0.1:4173/api/health
```

该流程保留已有环境文件、站点配置和业务数据。若新版本需要变更 systemd/Nginx 配置，先对比 `deploy/` 的模板，再应用对应变更。

## AI 与视频

通过系统软件源安装 FFmpeg 和 FFprobe，或为服务指定已安装的 FFmpeg 绝对路径。RTSP/RTMP/HTTP 视频源应当能从服务器网络访问。本地 YOLO 是可选依赖，安装时需网络，CPU 推理示例：

```bash
sudo /opt/smart-city-console/.venv/bin/python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
sudo /opt/smart-city-console/.venv/bin/python -m pip install -r /opt/smart-city-console/requirements-ai.txt
sudo systemctl restart smart-city-console
```

专用模型权重需自行提供。云端视觉模型统一使用 OpenAI Chat Completions 格式，服务商预设和自定义地址均保留；默认关闭，需配置密钥并明确允许发送所选点位抓拍。连接测试只发送生成的空白图片。

## 验证范围

Linux 包的目录结构、SHA-256 清单和脚本语法已检查。部署后先运行健康检查，再用实际浏览器验证登录、视频预览和地图。不同发行版需要核对本机 Python 3.13、FFmpeg、Nginx、systemd 和网络策略。服务器摄像头、第三方地图及模型服务需要在目标环境验收。
