import {existsSync} from 'node:fs';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const root=path.dirname(fileURLToPath(import.meta.url));
const py=path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
if(!existsSync(py)){console.error('请先运行安装脚本：powershell -ExecutionPolicy Bypass -File scripts/setup.ps1');process.exit(1);}
const child=spawn(py,['-m','uvicorn','backend.main:app','--host',process.env.URBAN_HOST||'127.0.0.1','--port',process.env.URBAN_PORT||'4173','--log-level','warning'],{cwd:root,stdio:'inherit',windowsHide:true,env:process.env});
console.log('智慧城管平台：http://'+(process.env.URBAN_HOST||'127.0.0.1')+':'+(process.env.URBAN_PORT||'4173'));
process.on('SIGINT',()=>child.kill('SIGINT'));process.on('SIGTERM',()=>child.kill('SIGTERM'));child.on('exit',code=>process.exit(code||0));
