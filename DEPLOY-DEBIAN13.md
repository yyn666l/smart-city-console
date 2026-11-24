# Debian 13 服务器部署

适用：Debian 13、Python 3.13。后端、网页、数据库、视频和云端识别均由同一项目提供；服务器运行不需要 Node.js。首次安装需能访问 Debian 软件源和 Python 包源。

## 含 MediaMTX 的一体部署包

上传 `smart-city-console-3.2.0-debian13-mediamtx.tar.gz`。包内包含 Debian 13 amd64 和 arm64 程序，安装时按服务器架构选用。下面的网段示例需替换成手机所在的实际内网或 VPN 网段。

```bash
mkdir -p ~/smart-city-install
tar -xzf smart-city-console-3.2.0-debian13-mediamtx.tar.gz -C ~/smart-city-install
cd ~/smart-city-install/smart-city-console
sha256sum -c MANIFEST.sha256
sudo bash scripts/install-debian.sh --media-publish-cidr 192.168.1.0/24
```

网站启动时会由 systemd 一起启动 MediaMTX。网页默认使用 TCP 8080。App 用 `rtmp://服务器IP:1935/patrol-01`，或 `srt://服务器IP:8890?streamid=publish:patrol-01`。手机使用的端口需要从指定网段放行。省略 `--media-publish-cidr` 时仅本机可以推流。RTSP 拉流和控制接口分别绑定服务器本机的 8554 和 9997。管理员从 **采集设备管理 → MediaMTX 接收** 查看和控制接入。

MediaMTX 的配置位于 `/etc/smart-city-mediamtx.yml`。可以用 `sudo systemctl status smart-city-console smart-city-mediamtx` 查看两个进程，用 `sudo journalctl -u smart-city-mediamtx -n 100` 查看接收日志。安装脚本适用于首次部署，已有站点需按下文更新程序流程操作。

## 首次安装

私有仓库可用具备读取权限的 GitHub 账号克隆，进入源码目录后运行 `sudo bash scripts/install-debian.sh`。需要离线传输程序或 MediaMTX 一体部署时使用交付包。

上传 `smart-city-console-3.2.0-debian13.tar.gz` 到服务器，在一个新目录解压：

```bash
mkdir -p ~/smart-city-install
tar -xzf smart-city-console-3.2.0-debian13.tar.gz -C ~/smart-city-install
cd ~/smart-city-install/smart-city-console
sudo bash scripts/install-debian.sh
```

安装脚本安装 Python、FFmpeg、Nginx 等依赖，建立独立 Python 虚拟环境，安装完整锁定依赖，配置并启用服务。它不会覆盖已有项目目录或站点配置，不删除 Nginx 原有站点，也不修改防火墙或云安全组。

默认访问 `http://服务器IP:8080`。使用其他端口或域名时，在首次安装命令中指定：

```bash
sudo bash scripts/install-debian.sh --http-port 8088 --server-name city.example.com
```

云安全组或系统防火墙如有访问限制，需要放行所选入口端口。4173 是后端内部端口，绑定本机 127.0.0.1。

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
| Nginx 站点 | `/etc/nginx/sites-available/smart-city-console` |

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

FFmpeg/FFprobe 由 Debian 软件包提供。RTSP/RTMP/HTTP 视频源应当能从服务器网络访问。本地 YOLO 是可选依赖，安装时需网络，CPU 推理示例：

```bash
sudo /opt/smart-city-console/.venv/bin/python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
sudo /opt/smart-city-console/.venv/bin/python -m pip install -r /opt/smart-city-console/requirements-ai.txt
sudo systemctl restart smart-city-console
```

专用模型权重需自行提供。云端视觉模型统一使用 OpenAI Chat Completions 格式，服务商预设和自定义地址均保留；默认关闭，需配置密钥并明确允许发送所选点位抓拍。连接测试只发送生成的空白图片。

## 验收范围

交付前验证了 Windows 上的独立 Python 3.13 环境、后端测试、真实视频浏览器流程、云端模拟接口、主题、备份恢复和解压包启动；Linux Shell 进行了语法检查。当前电脑没有可运行的 Debian/WSL/Docker 环境，也未连接目标服务器，因此 systemd、Nginx、服务器摄像头与现场 AI 准确率须在目标服务器完成实机验收，不能以本机测试替代。

部署依赖按 [Debian 13 发布说明](https://www.debian.org/releases/trixie/release-notes/whats-new.en.html) 与 [PyTorch 官方安装说明](https://pytorch.org/get-started/locally/) 核对；项目锁定依赖的 Linux x86_64 安装包已验证可解析下载。
