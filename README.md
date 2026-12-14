# Linux 데스크톱 입력 API

이 PC의 로그인된 X11 데스크톱에 키보드와 마우스 이벤트를 보냅니다. 키보드 이벤트는 현재 포커스된 창에 전달되고, 마우스 클릭은 현재 포인터 위치에서 발생합니다.

## PC에서 실행

X11 데스크톱에 로그인한 사용자로 해당 세션의 터미널에서 실행합니다. Python 3, `libX11.so.6`, `libXtst.so.6`가 필요합니다.

```bash
read -rsp 'API token: ' CONTROLLER_API_TOKEN
echo
export CONTROLLER_API_TOKEN
python3 server.py
```

토큰은 `python3 -c 'import secrets; print(secrets.token_hex(32))'` 등으로 생성하고 호출자와 안전하게 공유합니다. 서버는 기본적으로 `127.0.0.1:8765`에서 실행되며, 포트는 `--port`로 지정할 수 있습니다.

## 외부에서 접속

이 PC에 SSH로 접속할 수 있는 외부 컴퓨터에서 아래 터널을 열어 둡니다. `PC_HOST`를 PC의 접속 가능한 주소로 바꿉니다.

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8765:127.0.0.1:8765 iotsys@PC_HOST
```

호출 도구나 AI 에이전트가 실행되는 환경에서 터널을 열고, 그 환경에 토큰을 `CONTROLLER_API_TOKEN`으로 주입합니다. 같은 PC에서 호출하는 경우 SSH 터널은 생략합니다.

## AI 에이전트용 호출 규약

기본 URL은 `http://127.0.0.1:8765`입니다. 모든 요청에는 `Authorization: Bearer <토큰>` 헤더를 넣고, POST 요청에는 `Content-Type: application/json`을 넣습니다.

| 메서드와 경로 | JSON 요청 | 동작 |
| --- | --- | --- |
| `GET /v1/screen` | 없음 | `{"width":1920,"height":1080}` 형식으로 화면 크기 반환 |
| `POST /v1/mouse/move` | `{"x":400,"y":300}` | 화면 왼쪽 위를 원점으로 하는 픽셀 좌표로 이동. 범위는 각각 `0..width-1`, `0..height-1` |
| `POST /v1/mouse/click` | `{"button":"left","count":1}` | 현재 위치에서 클릭. 버튼은 `left`, `middle`, `right`. 횟수는 1 또는 2이며 생략 시 1 |
| `POST /v1/mouse/scroll` | `{"steps":-3}` | 양수는 위로, 음수는 아래로 스크롤. 절댓값은 1~20 |
| `POST /v1/keyboard/press` | `{"keys":["Control_L","a"]}` | 배열 순서대로 누르고 역순으로 뗌. 키는 1~8개이며 중복 불가 |

키 이름은 현재 X11 키맵에 있는 기본 키 심볼을 사용합니다. 예를 들어 Enter는 `["Return"]`, Esc는 `["Escape"]`, Ctrl+A는 `["Control_L","a"]`, 대문자 A는 `["Shift_L","a"]`입니다. 한글을 포함한 문자열을 API에 직접 전달하는 기능과 화면 캡처 기능은 제공 범위 밖입니다.

좌표를 사용할 때 화면 크기를 먼저 읽고, 별도로 받은 화면 이미지나 사용자가 알려준 위치를 기준으로 이동한 뒤 클릭합니다. 여러 입력은 각각의 응답을 받은 다음 순차적으로 보냅니다. HTTP 200과 `{"ok":true}`는 입력을 X11에 전달했다는 뜻입니다. 대상 앱에서 의도한 결과가 발생했는지는 별도로 확인합니다. 응답이 끊기거나 타임아웃이 난 경우 입력이 이미 실행됐을 수 있으므로 클릭이나 키 입력을 자동으로 재전송하지 않습니다.

오류 응답의 본문은 `{"error":"..."}`입니다. 400은 잘못된 입력, 401은 인증 실패, 404는 경로 오류, 415는 콘텐츠 유형 오류, 500은 X11 입력 오류입니다.

```bash
curl -fsS -H "Authorization: Bearer $CONTROLLER_API_TOKEN" \
  http://127.0.0.1:8765/v1/screen

curl -fsS -H "Authorization: Bearer $CONTROLLER_API_TOKEN" \
  -H 'Content-Type: application/json' -d '{"x":400,"y":300}' \
  http://127.0.0.1:8765/v1/mouse/move
```
