# Hugging Face Space 임시 배포 (GitHub 복구 전까지)

GitHub 저장소가 막혀 Streamlit Community Cloud 앱이 코드를 못 받는 동안, GitHub 를 거치지 않고
로컬 작업본을 Hugging Face(HF) Docker Space 에 직접 올려 홈페이지를 임시로 띄우는 절차다.
복구되면 이 Space 는 내린다(아래 마지막 항목).

## 절차
1. **HF 가입·토큰**: huggingface.co 가입 → Settings > Access Tokens 에서 *Write* 권한 토큰 발급. 토큰은 채팅·파일에 적지 않는다.
2. **Space 생성**(웹): New Space → SDK **Docker**(Blank). 공개 여부를 고른다.
   - Public: 업로드한 코드가 누구에게나 보인다(원래 GitHub 저장소도 공개였다). 앱 화면도 누구나 접속.
   - Private: 로그인한 본인(권한 있는 사람)만 접속.
3. **Secrets 등록**: Space Settings > Variables and secrets > *New secret*. 값은 이 문서에 적지 않는다.
   - 권장(개별 환경변수, Settings 가 실제로 읽는 이름만): `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`,
     `R2_BUCKET`(또는 `R2_BUCKET_NAME`), 필요하면 `R2_ENDPOINT_URL`. 그 밖의 이름은 `src/purchase_price/config.py` 의 Settings 필드(대문자)를 따른다.
     `R2_READ_*` 이름과 `[r2_read]` 표는 개별 환경변수로는 읽히지 않고, 아래 `STREAMLIT_SECRETS_TOML`(또는 `_B64`) 경로에서만 통한다.
     운영에는 쓰기 권한이 없는 **읽기 전용 R2 키**를 쓰길 권장한다.
   - 대안: Streamlit Cloud 의 Secrets 화면 내용을 통째로 `STREAMLIT_SECRETS_TOML` 로 붙여넣는다(`[r2_read]` 같은 표 유지).
     여러 줄 붙여넣기가 불안하면 `base64 -w0 secrets.toml` 결과를 `STREAMLIT_SECRETS_TOML_B64` 로 넣는다.
     형식이 틀리면 로그에 경고 한 줄만 나오고 파일은 쓰이지 않는다(값은 출력되지 않음).
4. **목록 점검**(업로드 없음): `bash scripts/deploy_hf_space.sh --dry-run` — 올라갈 파일만 출력. `.env`·`.github`·`.claude`·`docs`·`tests`·`secrets.toml` 이 없어야 한다.
   커밋된 파일(HEAD)만 대상이므로 새 파일은 먼저 커밋한다.
5. **업로드**: `pip install -U huggingface_hub` 후 `HF_TOKEN=... bash scripts/deploy_hf_space.sh <hf-user>/bp-price-research`
   (Space 의 `.gitattributes` 를 보존하려고 `--delete` 를 쓰지 않는다. 더 이상 올리지 않는 옛 파일은 Space 웹의 Files 에서 직접 지운다).
6. **빌드 확인**: Space 페이지 > Logs 에서 Docker 빌드와 `streamlit run` 기동을 본다. 접속 주소는 `https://<hf-user>-bp-price-research.hf.space`(Space 페이지의 *Embed this Space* 에서도 확인).

## 알아둘 점
- 무료 CPU 한도·절전(잠들기)·재기동 시 R2 인덱스 재다운로드 시간·메모리 한도 적합 여부: (확인 필요) — 이 Run 에서는 실제 HF 를 호출하지 않아 확인하지 못했다.
- Docker 이미지 빌드는 로컬에 docker 가 없어 (미검증)이다. 첫 빌드 로그로 확인한다.
- iframe 안 파일 업로드를 위해 XSRF 보호를 끈다(`launch.py`). 임시 배포라 감수한 설정이다.

## 복구 후 정리
GitHub 가 복구되면 Streamlit Cloud 앱을 다시 연결하고, HF Space 는 Settings 에서 Pause 하거나 Delete 한다(토큰도 폐기).
