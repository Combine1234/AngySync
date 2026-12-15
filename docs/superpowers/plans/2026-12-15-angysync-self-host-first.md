# AngySync Self-Host First Implementation Plan

> เอกสารนี้เก็บแผนต่อยอดจากฐานเดิม ดู [คู่มือไทย](../../README.th.md) สำหรับคำสั่งที่ใช้ได้จริง รุ่นปัจจุบันเพิ่ม `host`, `map --watch`, การเชิญผ่านลิงก์, การจับคู่ Agent แบบจำกัดสิทธิ์, ประวัติการถามตอบ, ธีมเว็บ และชุดทดสอบแยกแต่ละส่วนแล้ว รายการด้านล่างเฉพาะที่เหลือยังเป็นข้อเสนอ

**Goal** — เจ้าของเปิดห้องบนเครื่องตน เพื่อนอีกเครื่องใช้ Git เดิม เข้าร่วมผ่าน HTTPS และรับไฟล์ใหญ่เวอร์ชันที่ตรงกับงานได้อย่างมั่นใจ

**Architecture** — รักษาโครงสร้าง FastAPI หนึ่งโปรเซสต่อ data directory ใช้ SQLite กับดิสก์ส่วนตัว เว็บกับ CLI ใช้ API เดียวกัน เพิ่มความสามารถแบบทยอยเปิดโดยไม่บังคับสมัคร Cloud แยกสิทธิ์ AI ออกจากคนก่อนเพิ่มการลงคะแนนที่เปลี่ยนกฎจริง

**Tech Stack** — Python 3.11+, SQLite 3.35+, FastAPI, httpx, MCP stdio, JavaScript แบบ ES modules, pytest, Playwright, uv และ Docker Compose ที่มีอยู่

**Spec** — [เส้นทางผู้ใช้ สถาปัตยกรรม และขอบเขต](../specs/2026-12-15-angysync-self-host-first.md) · [ต้นแบบหน้าห้อง](../../prototypes/angysync-room.html) · ฐาน `ed4c4a2`

## Global Constraints

- ติดตั้งเองได้เต็มเส้นทางบนเครือข่ายของทีม ใช้ Git เดิมและรองรับโฟลเดอร์ธรรมดา การเข้าห้องไม่ตั้งค่า remote, ทำ commit, clone โค้ด หรืออัปโหลดไฟล์เอง
- รับ HTTP เฉพาะ loopback ในไคลเอนต์ ใช้ HTTPS จากเครื่องอื่น ไม่เปิดพอร์ต 8844 สู่สาธารณะ กุญแจ operator อยู่กับผู้ดูแล ห้ามใส่กุญแจถาวรในลิงก์ ข้อความ AI log ภาพหน้าจอ หรือ repo ส่งเฉพาะลิงก์ส่วนตัวที่มีรหัสครั้งเดียวใน fragment ตามวัตถุประสงค์เท่านั้น
- API ดึง room และสมาชิกจากสิทธิ์ที่ยืนยันแล้วทุกครั้ง เส้นทางไฟล์อิง `paths.portable` และ `paths.key` เท่านั้น การเผยแพร่ต้องผ่านการตรวจสิทธิ์ SHA-256 ขนาดจริง base และกฎการจองเดิม
- เก็บ `/v1`, `angysync put/get`, `--revision` และการแจ้งเตือนตามลำดับของคู่กรณีไว้ ใช้ polling เดิมก่อน หน้าต้นแบบใช้ข้อมูลสมมติ ห้ามคัดลอก inline script จากต้นแบบเข้าแอปที่ใช้ CSP
- กำหนดค่าเดิมของรุ่นทดลองเป็นฐาน คำเชิญใช้ครั้งเดียว 3,600 วินาที จองไฟล์ 120 วินาที ส่งชิ้นละไม่เกิน 8 MiB อัปโหลดค้าง 24 ชั่วโมง โควตาปริยาย 20 GiB ต่อห้อง รวมเวอร์ชันเก่าและงานค้าง
- ทุกขั้นที่ระบุไฟล์และ API ใหม่ด้านล่างคือข้อเสนอสำหรับการพัฒนา ชื่อคำสั่งในขั้นทดสอบที่เพิ่มขึ้นจะใช้ได้หลังทำขั้นนั้นเสร็จเท่านั้น

## Review Focus

1. โฮสต์เห็น localhost ใช้ได้ เพื่อนยังเข้าไม่ได้ ต้องชี้จุดที่ติดและเก็บรหัสเชิญไว้จนยืนยันจริง → งาน 1
2. การนับหน้าไฟล์มากกว่า 500 รายการ ชื่อที่ต่างแค่ตัวพิมพ์หรือ Unicode และการสลับห้องต้องไม่ทำไฟล์หายหรือปะปน → งาน 2
3. เน็ตหลุดใกล้จบ มีไฟล์ปลายทางเกิดขึ้นระหว่างทาง หรือเวอร์ชันล่าสุดเปลี่ยน ต้องรับต่อเฉพาะเวอร์ชันเดิมและไม่ทับงาน → งาน 3
4. คนเปิดหลายแท็บ หลุดแล้วกลับมา หรือมีงานค้าง ต้องแสดงสถานะคนและตัวเชื่อมตามหลักฐานและไม่ประกาศซ้ำ → งาน 4
5. ดิสก์เต็ม แบ็กอัปมีงานส่งค้าง หรืออัปเกรดจากฐานเก่าแล้ว rollback ต้องไม่สูญเสียเวอร์ชันที่ประกาศแล้ว → งาน 5

---

## ลำดับปล่อย

**จุดตัดสำหรับรุ่น 0.2 ที่เสนอ** งาน 1–3 กับงาน 5 ทำให้เส้นทางเชิญเพื่อนและส่งไฟล์ครบ งาน 4 เพิ่มสถานะคนเข้าห้องในเว็บธีมใหม่ ให้รวมในรุ่นเดียวกันหากผ่านเกณฑ์ เงื่อนไขสำคัญคือผู้ใช้ต้องทำงานหลักได้โดยไม่ต้องติดตั้ง AI หรือใช้บริการเรา พัฒนา authentication ของ agent และมติในรอบถัดไปโดยไม่ขวางการปล่อยรุ่นนี้

### งาน 1 · ตั้งโฮสต์และชวนเพื่อนจากอีกเครื่อง

**ไฟล์** เพิ่ม `angysync/doctor.py`, `angysync/web/connect.html`, `angysync/web/connect.js`, `tests/test_onboarding.py` แก้ `angysync/cli.py`, `angysync/server.py`, `angysync/web/app.js`, `tests/test_network.py`, `docs/provider.md` และ `docs/README.th.md`

**อินเทอร์เฟซ** เสนอ `angysync doctor --server ORIGIN` เรียก `server_url(value: str) -> str` เดิมและ `GET /health` โดยไม่ส่ง token ผล `{origin, reachable, version, scope, reason}` ระบุเฉพาะมุมมองของเครื่องที่รัน `GET /connect` เสิร์ฟหน้า setup จาก origin เดียวโดยไม่ต้องรู้ชื่อห้อง ใช้ form ยืนยัน `POST /v1/join` เดิมผ่านหน้าเว็บหลัก

- [ ] เขียน `test_doctor_loopback_is_local_only`, `test_remote_requires_https`, `test_unreachable_does_not_prompt_for_invite` และ `test_connect_preview_cannot_redeem` โดยเปิด URL ซ้ำสองครั้ง แล้วใช้รหัสเดิมเข้าห้องได้เพียงครั้งเดียว
- [ ] รัน `uv run --locked pytest -q tests/test_onboarding.py` ให้พบการขาดคำสั่งหรือ route จริงก่อนเพิ่ม implementation
- [ ] เพิ่มการตรวจด้วย timeout และข้อความแยก DNS, TLS และเซิร์ฟเวอร์ไม่ตอบ ไม่ตาม redirect ให้เจ้าของระบุ HTTPS origin ที่ทีมใช้งานเมื่อเปิดจาก localhost ห้ามเชื่อ Host header เพื่อสร้างลิงก์อัตโนมัติ
- [ ] หน้าเชิญแยก “คัดลอกลิงก์ตั้งค่า” ออกจากรหัสส่วนตัว แสดงคำอธิบายเว็บอย่างเดียวและ CLI โดยไม่บังคับผูก Git เมื่อเปิด URL ไม่มีการเรียก join หรือเปิด AI โดยอัตโนมัติ
- [ ] รัน `uv run --locked pytest -q tests/test_onboarding.py tests/test_network.py` ตรวจผลผ่านพร้อมทดสอบจริงจากอีกเครื่องผ่าน HTTPS ส่ง PR เฉพาะ onboarding พร้อมคู่มือทั้งสองภาษา

### งาน 2 · เปิดโฟลเดอร์กลางและเลือกไฟล์คู่กับ Git

**ไฟล์** เพิ่ม `angysync/web/folders.js`, `tests/test_folders.py` แก้ `angysync/files.py`, `angysync/web/app.js`, `angysync/web/transfers.js`, `angysync/web/app.css`, `tests/test_dashboard.py` และ `docs/api.md`

**อินเทอร์เฟซ** เพิ่ม `GET /v1/folders?prefix=assets&after=CURSOR&limit=100` ให้ prefix ว่างหมายถึงราก คืน `{folders,files,next}` ทีละระดับ เรียงตามชนิดและ path key ที่ normalize แล้ว ใช้ cursor แบบ keyset ผูกห้องและ prefix ค่า `limit` 1–500 รายการไฟล์ใช้ metadata เดิมรวม revision ประวัติใช้ `GET /v1/files?path=...` ต่อไป

- [ ] เพิ่ม `test_tree_pages_and_unicode` ใช้ 501 ไฟล์ เลือก v2 ของ path ที่ casing ต่างไป ให้เห็นชื่อเดียวกับ v2 ตรวจ `assets` แยกจาก `assets-old` และปฏิเสธ cursor ผิดห้องหรือผิด prefix
- [ ] เพิ่ม `test_tree_file_directory_collision` ให้ไฟล์เก่า `art` และโฟลเดอร์เสมือน `art/` เปิดได้ทั้งคู่โดยแยกชนิด ห้ามเปลี่ยนฐานข้อมูลเพื่อลบไฟล์เก่าที่ชื่อกำกวม
- [ ] รัน `uv run --locked pytest -q tests/test_folders.py` ให้พบ route ขาด จากนั้นเพิ่ม query เลือกเวอร์ชันล่าสุดแยกตามห้อง ใช้ขอบเขตทั้ง segment และเรียกตัวตรวจพาธเดิม ไม่รับพาธจริงจากเครื่องผู้ใช้
- [ ] ทำ breadcrumb เริ่มที่ชื่อห้อง แสดงชื่อไฟล์ ขนาด ผู้ส่ง รุ่น เวลา revision และสถานะจอง เปิดประวัติของไฟล์นั้นแล้วรับจาก immutable ID แสดง quota รวม reserved หาก browser ไม่มี streaming picker ให้คัดลอกคำสั่ง CLI สำหรับไฟล์ใหญ่ตามของเดิม
- [ ] รัน `uv run --locked pytest -q tests/test_folders.py tests/test_files.py` และ `uv run --locked --group browser pytest -q tests/test_dashboard.py` ให้ผ่าน ยืนยันว่าเปิด v1 ได้แม้มี v2 แล้ว ส่ง PR โฟลเดอร์และเอกสาร API

### งาน 3 · ดาวน์โหลดต่อได้เมื่อเครือข่ายขาด

**ไฟล์** เพิ่ม `angysync/resume.py`, `tests/test_resume.py` แก้ `angysync/transfer.py`, `angysync/cli.py`, `scripts/verify_transfer.py` และ `docs/README.th.md`

**อินเทอร์เฟซ** เพิ่ม `angysync get VERSION_ID OUTPUT --resume` เรียก `fetch_resumable(client: Client, version_id: str, destination: Path) -> str` คืน SHA-256 เมื่อสำเร็จ คง `get` ปกติแบบไม่ทิ้งไฟล์ชั่วคราว ใช้ `GET /v1/files/{id}` กับ Range และ ETag เดิม

- [ ] เขียน `test_partial_then_exact_version` ให้ตัดการรับหลังชิ้นแรก เผยแพร่เวอร์ชันถัดไป แล้วรับต่อ ID เดิม ผ่านเมื่อได้แฮชของรุ่นที่เลือก
- [ ] เขียน `test_no_append_on_200_or_wrong_range`, `test_corrupt_partial_never_installs`, `test_rejects_changed_destination_or_link` และ `test_revoked_reader_cannot_resume` ตรวจว่าปลายทางเดิมยังเหมือนเดิมทุกไบต์
- [ ] รัน `uv run --locked pytest -q tests/test_resume.py` ให้ล้มตรง flag หรือฟังก์ชันที่ขาด แล้วเก็บส่วนที่รับไว้ในไฟล์ชั่วคราวที่สร้างแบบ exclusive ข้างปลายทาง ผูกสถานะกับ provider, room, version ID, ขนาดและแฮช ห้ามเขียน token ในข้อมูลกำกับ
- [ ] รับต่อเฉพาะ 206 ที่ Content-Range, ETag และขนาดตรง หากตอบ 200 ให้เริ่มใหม่ในไฟล์ใหม่ ห้ามต่อท้ายข้อมูลเดิม ตรวจ hash ทั้งไฟล์อีกครั้งก่อนติดตั้งแบบไม่ทับปลายทาง ปฏิเสธลิงก์และปลายทางในพื้นที่ข้อมูลรับรอง ตรวจพื้นที่ก่อนรับและมีวิธีทิ้งงานค้าง
- [ ] รัน `uv run --locked pytest -q tests/test_resume.py tests/test_clients.py tests/test_files.py` และ `uv run --locked python scripts/verify_transfer.py --mib 257` หลังปรับสคริปต์ให้ตัดทั้งขาส่งและรับ ตรวจว่าคนละสมาชิกได้ขนาดและแฮชตรงกัน แล้วส่ง PR เฉพาะการรับต่อ

### งาน 4 · สถานะคนเข้าห้องในเว็บ terminal

- [x] ใช้ธีมดำ ปุ่มหลักสีน้ำเงิน โลโก้พิกเซล แถบซ้ายพับได้ และกรอบหน้าต่างสามจุดกับหน้าเข้าและห้องจริง เพิ่มการตรวจ [หน้าจอและการใช้คีย์บอร์ด](../../../tests/test_dashboard.py) โดยไม่แก้ API

**ไฟล์** เพิ่ม `angysync/activity.py`, `angysync/web/activity.js`, `tests/test_activity.py` แก้ `angysync/store.py`, `angysync/room.py`, `angysync/server.py`, `angysync/chat.py`, `angysync/web/index.html`, `angysync/web/app.css`, `angysync/web/app.js`, `tests/test_dashboard.py` และ `docs/api.md`

**อินเทอร์เฟซ** `record_event(s: Session, kind: str, subject_id: str) -> int` บันทึกกิจกรรมห้องใน transaction ของเหตุการณ์ต้นทาง `GET /v1/events?after=N` คืน `{events,cursor}` แยกจากข้อความส่วนตัว `POST /v1/presence` ส่ง `{session_id, client}` โดย client เป็น web หรือ cli เซิร์ฟเวอร์ใช้ตัวตนที่ยืนยันแล้วกับเวลาเซิร์ฟเวอร์ อ่านรายชื่อที่ยังออนไลน์จาก `GET /v1/presence` โดยไม่เปลี่ยนความหมายของ `/state.members`

- [ ] เพิ่ม `test_join_event_once_across_refresh`, `test_multiple_tabs_one_online_member` และ `test_expired_presence_is_independent_of_lease` ใช้นาฬิกาจำลองให้แตะ 89 และ 90 วินาที ยืนยันว่าการหมดสถานะสดไม่ปล่อย lease 120 วินาทีโดยพลการ
- [ ] เพิ่ม `test_events_do_not_leak_private_data` และ `test_cursor_replay_after_reconnect` ตรวจห้องอื่น การถอนสิทธิ์ การดึงซ้ำ รวมทั้งยืนยันว่า DM ข้อความเตือนชนไฟล์เฉพาะคู่กรณี และ credential ไม่อยู่ใน stream ส่วนรวม
- [ ] รัน `uv run --locked pytest -q tests/test_activity.py` ให้ล้มก่อนเพิ่มตาราง `events` และ `presence_sessions` สร้าง index ตามห้องและ cursor ผูก session กับสมาชิกเดิมเท่านั้น บันทึก `member.joined` ครั้งเดียวพร้อมการแลกรหัสสำเร็จ ห้ามสร้างจากการโหลดหน้าเว็บ
- [ ] ให้เว็บและ CLI ห้องแชตส่ง heartbeat ทุก 30 วินาที รวมหลาย session ของคนเดียวกันก่อนนับจำนวนคน แสดงเวลาล่าสุดเมื่อเน็ตหลุด คืนสถานะจาก cursor หาก history ไม่ครบให้โหลดสถานะตั้งต้นใหม่ แล้วค่อยดึงเหตุการณ์เพิ่ม
- [ ] นำสถานะคนกับกิจกรรมในต้นแบบมาแสดงเมื่อ API พร้อม เก็บการคุยส่วนตัว งานและ inbox เดิมไว้ มีสีพร้อมไอคอนและข้อความ อ่านได้บนมือถือ รองรับ Escape และการคืนโฟกัส สถานะ agent ที่ยังไม่มีหลักฐานให้แสดง “ยังไม่เชื่อม AI” ซ่อนปุ่มฟีเจอร์ที่เซิร์ฟเวอร์ไม่รองรับ
- [ ] รัน `uv run --locked pytest -q tests/test_activity.py tests/test_coordination.py tests/test_network.py` และ browser test โหมดจอกว้างกับมือถือ ตรวจหนึ่งกิจกรรมต่อการเข้าห้องจริงและไม่มีการแจ้งเตือนข้ามคน จากนั้นส่ง PR เฉพาะส่วนกิจกรรม

### งาน 5 · การจัดเก็บ กู้คืน และชุดปล่อยให้คนอื่นโฮสต์

**ไฟล์** เพิ่ม `tests/test_recovery.py`, `docs/release-self-host.md` แก้ `angysync/files.py`, `angysync/store.py`, `README.md`, `docs/README.th.md`, `docs/provider.md`, `SECURITY.md`, `CHANGELOG.md` และ `.github/workflows/checks.yml`

**อินเทอร์เฟซ** คง `Store.db(write=True)` เป็นขอบเขตการเขียน เพิ่มการตรวจเวอร์ชัน schema ก่อนย้ายข้อมูล การสร้าง upload ใหม่ต้องอยู่ในโควตาห้องและมีพื้นที่จริงหลังหักขนาดที่ยังต้องเขียนของทุกห้องกับพื้นที่เผื่อโฮสต์ ตอบ 413 เมื่อเกินโควตาและ 507 เมื่อดิสก์ไม่พอ ห้ามเปิดเผยขนาดดิสก์รวมใน API สมาชิก

- [ ] เพิ่ม `test_restore_previous_schema_and_partial_upload` ใช้ข้อมูล fixture รุ่นเดิมที่สร้างในเครื่อง หยุดบริการ สำรองทั้ง data directory ไปพื้นที่จำลอง ย้าย schema สองครั้ง ตรวจแชต ไฟล์สองรุ่น checksum สิทธิ์ และส่งงานค้างต่อได้
- [ ] เพิ่ม `test_failed_publish_preserves_prior_version`, `test_shared_disk_reservations_across_rooms` และ `test_restore_rolls_back_from_backup` จำลองพื้นที่ไม่พอโดยไม่เติมดิสก์จริง รัน `uv run --locked pytest -q tests/test_recovery.py` ให้พบข้อจำกัดเดิมก่อนเพิ่มตัวตรวจ
- [ ] ทำคู่มือให้หยุดระบบ สำรองฐานข้อมูล sidecar, objects และข้อมูลลับในพื้นที่ป้องกัน กู้เข้าที่ใหม่ ทดสอบก่อนเปลี่ยนเส้นทางผู้ใช้ หากการย้ายล้มเหลว ใช้ข้อมูลชุดเดิมพร้อมแอปรุ่นเดิมโดยไม่เปิดสองโปรเซสบนพื้นที่เดียว
- [ ] ตรวจ install จาก wheel และ tag ที่ตั้งใจปล่อยในสภาพแวดล้อมสะอาด ตรวจ compose volume ยังอยู่เมื่อ restart รัน health check, สร้างห้อง, เข้าจากอีกเครื่อง, รับไฟล์, ทดสอบถอนสิทธิ์ และกู้คืน เขียนวิธีอัปเกรดและย้อนรุ่นทั้งไทยกับอังกฤษ
- [ ] รันชุดตรวจด้านล่าง บันทึกผลจริงพร้อมรุ่น OS และขนาดไฟล์ ส่ง PR เอกสารและความพร้อมปล่อย แยกการสร้าง tag และเผยแพร่สู่สาธารณะออกจากขั้นตรวจ

## ชุดตรวจก่อนปล่อย

รันจากราก repo โดยใช้ environment แยกกับคีย์ทดสอบเท่านั้น

```sh
uv sync --locked
uv run --locked ruff check angysync tests scripts
uv run --locked ruff format --check angysync tests scripts
uv run --locked pytest -q --ignore=tests/test_dashboard.py
uv run --locked --group browser pytest -q tests/test_dashboard.py
uv run --locked python scripts/verify_transfer.py --mib 257
uv build
git diff --check
```

บนเครื่องที่มี Chrome อยู่แล้วกำหนด `ANGYSYNC_BROWSER=chrome` สำหรับ browser test หรือใช้ Chromium ตาม [CONTRIBUTING.md](../../../CONTRIBUTING.md) บน runner ที่มี Docker ให้รัน smoke test ตาม CI เพิ่มอีกชุด ใช้เครื่องที่มีพื้นที่ว่างเหมาะสมสำหรับทดสอบไฟล์ 5,121 MiB ตาม [README](../../../README.md) และทดสอบผ่าน gateway ที่จะใช้จริง

| เกณฑ์ผ่านที่ต้องเห็น | หลักฐานที่ต้องเก็บโดยไม่ติดความลับ |
|---|---|
| เจ้าของ A เข้าจาก loopback เพื่อน B เข้าจากเครื่องอื่นทาง HTTPS | ผล health ของแต่ละฝั่ง สมาชิกถูกห้อง และเวลาจนรับไฟล์แรก |
| A กับ B ใช้คนละ Git branch แล้วจอง path เดียวกัน | ผู้ได้สิทธิ์หนึ่งคนและการแจ้งเตือนตรงคู่ ตรงลำดับเดิม |
| อัปโหลดและดาวน์โหลดขาดช่วง | ตำแหน่งที่เริ่มต่อ ขนาด แฮช และหลักฐานว่าไฟล์เดิมไม่ถูกทับ |
| ห้อง C และสมาชิกที่ถูกถอนสิทธิ์ | ไม่เห็นข้อมูลจากรายการ ค้นหา ดาวน์โหลดต่อ หรือกิจกรรมของห้อง A |
| หยุด เปิดใหม่ กู้คืน และย้อนรุ่น | ได้แชต สิทธิ์ และข้อมูลไฟล์ที่ตรงกับ snapshot ที่เลือก |

## หลังรุ่นแรก แบ่งเป็นโครงการย่อยที่ทดสอบได้แยกกัน

| ลำดับ | สิ่งที่จะส่งมอบ | เงื่อนไขทดสอบก่อนเปิด |
|---|---|---|
| 0.3 · ตัวตนคนและ AI | แยกสิทธิ์ตัวเชื่อมใน `angysync/bridge.py` กับ `angysync/store.py` เพิ่ม session ของ agent และตัวเลือกเปิดเผยโหมดในหน้าเชื่อม | credential ของ agent อ่าน DM ไม่ได้เมื่อไม่มีสิทธิ์ ลงคะแนนไม่ได้ การใส่ URL โดยยังไม่ยืนยันไม่ขึ้นสถานะเชื่อมแล้ว และตัวเชื่อมที่ไม่รายงานโหมดขึ้น “ไม่ระบุ” |
| 0.3 · คำถาม | เพิ่ม `/v1/questions` กับ answers เชื่อม job, version_id และ revision ได้ | เก็บเฉพาะที่ยืนยัน ค้นภาษาไทยได้ ไม่คัดลอก prompt หรือ DM ไปห้องโดยอัตโนมัติ |
| 0.4 · มติ | เพิ่ม `/v1/proposals` กับ `PUT /v1/proposals/{id}/vote` และบันทึกนโยบายแบบมีรุ่น ตรวจ `require_lease_for_update` ใน `files.py` ตอนเริ่มและตอน complete | 2 จาก 3 ผ่าน, 1 จาก 2 ไม่ผ่าน, โหวตซ้ำไม่เพิ่มคะแนน, หมดอายุ 24 ชั่วโมง, เปลี่ยนผู้มีสิทธิ์หรือฐานเก่าไม่เปลี่ยนกฎ, owner-only ใช้คนที่ยืนยันแล้ว ลองชนกันที่เสียงสุดท้ายต้อง apply ครั้งเดียว |
| Discord ทางเลือก | outbox ส่ง webhook เฉพาะเหตุการณ์ที่อนุญาต ใช้ตัวระบุ event ร่วมกับปลายทาง บันทึก retry และปิด mentions | จำลอง 429 และปลายทางล้มเหลว ห้องยังทำงานได้ ไม่มีการส่ง DM หรือข้อมูลสิทธิ์ และตรวจสิทธิ์ปลายทางทุกครั้งก่อนส่ง |
| Cloud แบบเชิญ | บัญชีหลายห้อง API key แยกแอป PostgreSQL ที่เก็บวัตถุแบบ private และส่งออกข้อมูล | ผ่านการทดสอบแยก tenant ทั้ง API, cache, worker และ restore กู้บัญชีและยกเลิกสิทธิ์ได้ มีเพดานและนโยบายเก็บข้อมูลก่อนรับผู้ใช้จริง |
| Remote MCP และเครื่องทำงาน | Remote MCP ผ่าน OAuth ทดสอบแยกตามแอป เครื่องรันงานหรือ SSH เป็นโครงการถัดไป | ยืนยันสิทธิ์แยกต่อห้องและเซสชัน ไม่มี credential ฝากใน prompt ทดสอบการแยก compute และเพดานค่าใช้จ่ายก่อนเปิดรันโค้ด |

**ข้อเสนอการเริ่มพัฒนา** ให้ผู้พัฒนาคนเดียวทำเส้นทางเชิญเพื่อนและโฟลเดอร์ก่อน ใช้การทดสอบกับเพื่อนคนจริงเป็นตัวตัดสินว่ารุ่นแรกพร้อมหรือยัง เมื่อได้ผลค่อยแยกงานตัวเชื่อม AI และมติออกเป็นแผนเฉพาะ ไม่ต้องรอ Cloud จึงจะปล่อยตัวติดตั้งเอง
