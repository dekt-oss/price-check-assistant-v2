# 나라장터 품목명의 원산지 표시

나라장터 품목명은 모델 앞에 `(JP)EMS-1052` 처럼 나라 표시를 붙인다. 2026-12-23 에 표시마다 상품 하나씩
나라장터 공식 상품 화면의 **상품원산지국가명** 칸과 대조했고, 63개 모두 그 나라였다.
CN·VN 은 `docs/F7_C5570_MULTISOURCE.md`, US 는 이전 작업에서 이미 확인했다.

- 주소: `https://goods.g2b.go.kr:8053/search/productSearchView.do?goodsIdntfcNo=<물품식별번호>`
- 의료(42)·실험(41) 품목의 거래에 나온 표시만 확인했다. 표에 없는 표시(`(부품)`, `(ZZ)` 등)는 계속 같은 제품으로 보지 않는다.
- 새 나라를 더하려면 같은 칸을 확인하고 이 표와 `LATER_VERIFIED_G2B_ORIGINS`(product_matching.py)에 함께 적는다.

## 모델명 하나가 여러 제품일 수 있을 때

`G5` 는 Heine 아네로이드식혈압계이면서 Hamilton 인공호흡기다. 다음 두 경우에는 이번에 더한 나라의 거래를
물어본 품목명과 나라장터 품목명이 같을 때만 넣고, 아니면 전처럼 뺀다(`rows_of_one_product`).

- 모델명이 두 품목 이상에 걸친다. 제조사가 하나여도 마찬가지다(Heine `BETA 200` 은 검안경이면서 이경이다).
- 모델명이 짧거나 숫자뿐이라 제품을 가리키기에 약하다(`SQ-2`, `ECO` — `is_weak_model_key`).

품목명이 맞아 새 거래를 넣을 때는 다른 제조사의 다른 품목 거래(표시 없음·CN·VN·US 포함)도 함께 뺀다.
같은 제조사의 거래 중 전부터 세던 것은 그대로 둔다. 이번에 더한 나라의 거래가 없는 모델은 전과 결과가 같다.

## 확인한 상품

| 표시 | 상품원산지국가명 | 물품식별번호 | 품목명 |
|---|---|---|---|
| AR | 아르헨티나(AR) | 20529021 | 의료용흡입기, San up, (AR)Ultrasonic Nebulizer No.3042 |
| AT | 오스트리아(AT) | 23403792 | 진공채혈관, Qiagen, (AT)622526, 1mL, 50개×4종/상자 |
| AU | 오스트레일리아(AU) | 23415157 | 부목, Ferno australia, (AU)DHS-390CF, 척추고정용 |
| BE | 벨기에(BE) | 22691893 | 레이저측정기, Bea, (BE)LZR-U920 |
| BG | 불가리아(BG) | 24354437 | 체외충격파치료기, BTL industries, (BG)BTL-6000 FSWT |
| BR | 브라질(BR) | 23950403 | 휘도측정기, Easylux, (BR)MiniReflecto Horizontal |
| CA | 캐나다(CA) | 23032928 | 호흡기용마스크, Southmedic, (CA)OM-1125-8, 성인용 |
| CH | 스위스(CH) | 22504710 | 분석용전자저울, Mettler-toledo, (CH)ME204, 0~220g |
| CZ | 체코(CZ) | 23643343 | 엽록소측정기, Photon system instruments, (CZ)FluorPen FP110 |
| DE | 독일(DE) | 24153029 | 탁상형냉장원심분리기, Eppendorf, (DE)5425R, 15060rpm |
| DJ | 지부티(DJ) | 10047520 | 당도계, Ivymen, (DJ)DR-101 |
| DK | 덴마크(DK) | 21051068 | 부목, Ambu, (DK)Perfit-ace, 목고정장치 |
| EE | 에스토니아(EE) | 22778268 | 의료용압통계, Myoton as, (EE)MyotonPro, 수동식 |
| ES | 스페인(ES) | 24100236 | 동물용식별칩주입기, Datamars iberica, (ES)BackHone Mini Transponders, 9.2mm |
| ET | 에티오피아(ET) | 20557959 | 시편제작기, Struers, (ET)Minitom |
| FI | 핀란드(FI) | 23680274 | 라디오존데, Vaisala, (FI)RS41-SG |
| FJ | 피지(FJ) | 22929600 | 부목, Ferno, (FJ)KED Pro, 머리척추고정용 |
| FR | 프랑스(FR) | 24881883 | 증류수제조기, Merck, (FR)Milli-Q EQ 7016, 16L/h |
| FX | 프랑스 메트로폴리탄(FX) | 25751989 | 천체망원경, Vaonis, (FX)Vespera Pro, 100배 |
| GB | 영국(GB) | 23000137 | 저출력심장충격기, Heartsine technologies, (GB)Samaritan PAD SAM 350P, 50~200J |
| GE | 그루지야(GE) | 20604348 | 광합성측정장치, ADC biosientific, (GE)ADC2250, 종자호흡및가스교환측정시스템 |
| GR | 그리스(GR) | 22199723 | 전극, Mettler toledo, (GR)InLab science 51343070, pH전극, 0~14pH |
| HK | 홍콩(HK) | 20199362 | 초순수제조기, Millipore, (HK)Milli-RX20 |
| HU | 헝가리(HU) | 23060549 | 기타가스분석기, Radosys, (HU)RSV100, 라돈 |
| ID | 인도네시아(ID) | 24669586 | 일회용격리가운, PT. Komitrando emporio, (ID)CNDIP-7, M/L/XL |
| IE | 아일랜드(IE) | 21757784 | 여과지, Millipore, (IE)JHWP09025, Omnipore membrane, 0.45μm, 90mm, 25장/팩 |
| IL | 이스라엘(IL) | 24923889 | 전기영동장치, Thermo fisher scientific, (IL)IB31001 |
| IN | 인도(IN) | 22292705 | 실체현미경, Labo america, (IN)KS-CXB, 쌍안생물현미경 |
| IS | 아이슬란드(IS) | 22553069 | 심해온도계, Star-oddi, (IS)DST Tilt, (부품)센서 |
| IT | 이탈리아(IT) | 22428598 | 척추고정판, Spencer, (IT)ST02061B, 405×1840×50mm |
| JP | 일본(JP) | 10044755 | 전자체온계, HFK, (JP)SQ-2, 겨드랑이용 |
| LI | 리히텐슈타인(LI) | 20761932 | 음량계, NTI, (LI)MR1 |
| LT | 리투아니아(LT) | 26285486 | 광전측정기기, LIGHT CONVERSION, (LT)CARBIDE-ORPHEUS, 630-2600nm |
| LU | 룩셈부르크(LU) | 23931905 | 지질탐지기, Advanced logic technology, (LU)BSL-CENT43-NMIB, (부품)Centralizer |
| LV | 라트비아(LV) | 23199957 | 방사선분광분석기, Baltic scientific instruments, (LV)GCDX-40180 |
| MM | 미얀마(MM) | 24633241 | 일회용격리가운, KM healthcare myanmar, (MM)GWN-803-CDN, Free |
| MS | 몬트세라트(MS) | 22162412 | 왕복식진탕기, Biosan, (MS)MR-12, shaker-rocker |
| MX | 멕시코(MX) | 23673188 | 적외선체온계, Keytronic, (MX)IRT6520, 귓속, 접촉식 |
| MY | 말레이시아(MY) | 22415693 | 기관용튜브·카테터, TELEFLEX MEDICAL SDN. BHD., (MY)112482-7.5, 안지름7.5mm |
| NL | 네덜란드(NL) | 21116651 | 저출력심장충격기, Laerdal AS, (NL)M5516A, (부품)충전용 |
| NO | 노르웨이(NO) | 20922492 | 응급구조용들것, Laerdal medical, (NO)Baxstrap 982500, 척추고정대 |
| NZ | 뉴질랜드(NZ) | 24273493 | 대기오염측정기, Syft, (NZ)A0815, (부품)Maintenance kit |
| PH | 필리핀(PH) | 24478276 | 분석용전자저울, Shimadzu, (PH)ATX224R, 220g |
| PK | 파키스탄(PK) | 22177561 | 경성후두경, sos medical, (PK)m02-009, 곡선형블레이드 |
| PL | 폴란드(PL) | 24016382 | 입체광학인상채득장치, 3Shape trios, (PL)S3P-2, 구강용 |
| PT | 포르투갈(PT) | 21093130 | 인공수정기, Draminski, (PT)Dog Ovulation Detector, 견배란측정기 |
| RO | 루마니아(RO) | 24581630 | 비색계, Hanna instruments, (RO)HI775 |
| RS | 세르비아(RS) | 25354602 | 편광기, Ellie LLC, (RS)sentry300 |
| RU | 러시아(RU) | 23825857 | 환자운반기, Laboratory of Technical Garments LLC, (RU)IZO.06.N X-BIO. Portable Isolator, 수동식 |
| SC | 세이셸(SC) | 22167699 | 기관용튜브·카테터, LMC, (SC)LMA-Supreme, 슈프림후두마스크 |
| SE | 스웨덴(SE) | 24113927 | 호기가스분석기, Masimo sweden, (SE)EMMA(mmHg) |
| SG | 싱가포르(SG) | 22869619 | 유전자증폭기, Life technologies, (SG)QuantStudio 5 |
| SI | 슬로베니아(SI) | 23157604 | 전력시험기, Metrel, (SI)MI2883 |
| SK | 슬로바키아(SK) | 25203172 | 초음파영상진단장치, Siemens medical solution, (SK)Acuson Redwood Diagnostic Ultrasound System, 범용 |
| SZ | 스와질랜드(SZ) | 23011058 | 시료주입기, Agilent technologies, (SZ)PAL3 RTC 120, 1~2500μL |
| TF | 프랑스령 남부영토(TF) | 25146490 | 레이저발생장치, Aerodiode, (TF)1550LD-3-2-1, 1550nm |
| TH | 태국(TH) | 21223078 | 수술용장갑, PRP, (TH)PROSAFE L, 240×101~121mm, 100착/bx |
| TN | 튀니지(TN) | 26427765 | 부목, DJO, (TN)82-0057-1, 척추고정 |
| TR | 터키(TR) | 22349389 | 응급의료용머리고정대, Attucho, (TR)Head Immobilizer(0750) |
| TW | 대만(TW) | 20525463 | 자동전자혈압계, Matsushita, (TW)BP 3AG1, 팔뚝형 |
| UA | 우크라이나(UA) | 23331873 | 두께게이지, Novetest, (UA)UT-1M, 0.8~300mm |
| VA | 바티칸 시국(교황청) | 24075416 | 적외선체온계, Tecnimed, (VA)VisioFocus PRO 06480, 피부/비접촉식 |
| ZA | 남아프리카(ZA) | 20896939 | 열량계, Cal2k, (ZA)ECO |
