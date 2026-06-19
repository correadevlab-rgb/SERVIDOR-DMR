# DMR Control Center

Interface administrativa web para gerenciar o laboratorio DMR em Debian:

- HBLink (`hblink3/hblink.cfg` e `hblink3/rules.py`)
- WebPTT (`hblink3/webptt.py`, executado dentro do processo HBLink)
- Motorola IPSC2HBP (`ipsc2hbp/ipsc2hbp.toml`)
- Hytera Homebrew Bridge (`Hytera_Homebrew_Bridge/settings.ini`)
- Servicos `hblink.service`, `ipsc2hbp.service` e `hytera.service`

## Recursos

- Dashboard com status ONLINE, OFFLINE, STARTING e ERROR.
- CPU, RAM, portas abertas e uptime por servico.
- START, STOP e RESTART por servico e em lote sem exigir root no modo padrao.
- WebPTT aparece separado no painel. Ao parar/iniciar WebPTT, o painel reinicia
  somente o HBLink com `WEBPTT_ENABLED=0/1`, mantendo a organizacao sem perder
  a integracao interna necessaria para RX/TX de audio.
- Editor visual do `hblink.cfg`.
- Gerador visual do `rules.py` com rotas direcionais `origem -> destino`.
- Modo **Somente ida** nao cria retorno automatico; para retorno use **Ida e volta**
  ou crie outra rota invertida.
- Preset TG10 de emergencia para TG29, TG105, TG200 e TG300.
- Editor do `ipsc2hbp.toml` com modo MASTER/PEER.
- Editor do `settings.ini` da Hytera.
- Topologia em tempo real via WebSocket.
- Logs em tempo real por WebSocket.
- Backups automaticos antes de salvar qualquer arquivo.
- Restauracao de backup.
- Login obrigatorio com senha PBKDF2-SHA256.
- WebPTT Admin com TGs disponiveis e status local.

## Instalacao

```bash
cd ~/Documentos/SERVIDOR-DMR/dmr-control-center
python3.13 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Defina uma senha inicial forte antes do primeiro start:

```bash
export DMR_ADMIN_PASSWORD='troque-por-uma-senha-forte'
```

Se essa variavel nao existir no primeiro start, o sistema cria o usuario `admin`
com a senha `admin123`. Troque em **Usuarios** imediatamente.

Copie o arquivo de ambiente:

```bash
cp dmr.env.example dmr.env
```

Revise principalmente:

```text
WEBPTT_RADIO_ID
WEBPTT_ENABLED
WEBPTT_CODEC_COMMAND
WEBPTT_DECODE_COMMAND
```

## Rodar manualmente

```bash
cd ~/Documentos/SERVIDOR-DMR/dmr-control-center
source venv/bin/activate
uvicorn app:app --host 0.0.0.0 --port 8090
```

Ou use o script:

```bash
./start-control-center.sh
```

O start geral do laboratorio tambem sobe o painel:

```bash
cd ~/Documentos/SERVIDOR-DMR
./start-dmr.sh
```

Para parar:

```bash
./stop-control-center.sh
```

Acesse:

```text
http://IP_DO_SERVIDOR:8090/
```

## Producao com systemd

Por padrao, os botoes START/STOP/RESTART do painel controlam os processos
diretamente pelo usuario local, igual ao `start-dmr.sh`. Isso evita pedido de
senha root.

Se voce quiser controlar via systemd, coloque no `dmr.env`:

```text
DMR_USE_SYSTEMD=1
```

Nesse modo, o usuario do painel precisa permissao sudo/polkit para manipular
`hblink.service`, `ipsc2hbp.service` e `hytera.service`.

Os units prontos ficam em `systemd/`:

- `hblink.service`
- `ipsc2hbp.service`
- `hytera.service`
- `dmr-control-center.service`

Copie para `/etc/systemd/system/` e ajuste o usuario/caminhos se necessario.

```bash
sudo cp systemd/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now hblink.service ipsc2hbp.service hytera.service dmr-control-center.service
```

Para permitir START/STOP/RESTART dos servicos sem pedir senha, configure sudoers
para o usuario que roda o painel:

```text
fabiano ALL=NOPASSWD: /bin/systemctl start hblink.service, /bin/systemctl stop hblink.service, /bin/systemctl restart hblink.service
fabiano ALL=NOPASSWD: /bin/systemctl start ipsc2hbp.service, /bin/systemctl stop ipsc2hbp.service, /bin/systemctl restart ipsc2hbp.service
fabiano ALL=NOPASSWD: /bin/systemctl start hytera.service, /bin/systemctl stop hytera.service, /bin/systemctl restart hytera.service
```

Em alguns Debian o caminho e `/usr/bin/systemctl`. Confira com:

```bash
command -v systemctl
```

## Backups

Antes de salvar, o painel cria backup em:

```text
dmr-control-center/backups/
```

Exemplos:

```text
hblink.cfg.20260618-102233.bak
rules.py.20260618-102244.bak
settings.ini.20260618-102300.bak
ipsc2hbp.toml.20260618-102315.bak
```

Ao restaurar um backup, o arquivo atual tambem recebe backup antes.

## Seguranca

- Use HTTPS via proxy reverso em producao.
- Defina `DMR_COOKIE_SECURE=1` quando o painel estiver atras de HTTPS.
- Troque a senha inicial.
- Restrinja a porta 8090 para a rede administrativa.
- Nao exponha esse painel diretamente na internet.

## Observacoes

O painel nao usa banco de dados. Ele grava diretamente nos arquivos existentes e
mantem apenas:

- `users.json`: usuario admin e hash da senha.
- `.session.key`: chave local para assinar sessoes.
- `backups/`: copias de seguranca.
- `logs/`: reservado para logs do proprio painel, se voce ativar depois.
