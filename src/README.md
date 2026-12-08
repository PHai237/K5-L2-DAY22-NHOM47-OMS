# Mã bài làm

Cập nhật FINALIZATION: đã chọn HA_oms_after (2).xml và HUNG_oms_after_r02.xml,
copy với tên chuẩn trong work/inbox/after/revisions/<SHA>/; không sửa tên ảnh.
Ba sửa đổi đã khớp xác nhận của Hải: seat wb15/wb20, occluded child_seat wb08.
Verify-submission exit 0; BEFORE và các bản AFTER cũ giữ nguyên. Nhiều phiên bản
trong Downloads nên không chạy intake tự chọn; script cũ cố ý dừng để giữ bằng chứng.
Nguồn hiện tại ghi trong reports/final_handoff/new-ha-receipt.json và HANDOFF.md.
Đây là cập nhật dữ liệu/tài liệu, không thêm tính năng. Descriptor Inspector đã
trỏ CSV checker mới và bỏ hàng đợi cũ; review log thật nằm ở qc/review_log.csv.

Trạng thái cập nhật 08/12/2026: đã nhận và bảo toàn HA OMS BEFORE và AFTER;
cả `exports/before/` và `exports/after/` có OMS 20 ảnh, Pose 8 ảnh. Không còn
thiếu XML thành viên. Các mô tả pending Hạ ở phần quy trình ban đầu bên dưới là
trạng thái trước khi tiếp nhận, không phải kết quả hiện tại.

### Xem bốn phiên bản và cập nhật dữ liệu

Hai ô Primary và Independent cho phép chọn BEFORE/AFTER riêng, dùng cùng bốn
chế độ hiển thị. Với Hạ–Hải, chọn **Primary BEFORE + Independent BEFORE** ở
wb11, wb13, wb15, wb17 để đánh giá bất đồng ban đầu. Independent AFTER chỉ là
bằng chứng bổ sung. Primary AFTER ở wb11–wb20 dùng đúng HA AFTER, không lấy BEFORE
hoặc independent để điền. Hàng đợi có nội dung và đường dẫn bằng chứng theo ảnh.

`work/visual_qc/rounds.json` chỉ định các nguồn AFTER và hàng đợi. Namespace
review cũ được giữ bằng `review_workspace_id`; không sửa bản ghi đã lưu. Review
mới ghi thêm context phiên bản và fingerprint; CSV vẫn đúng năm cột của mẫu
giảng viên, context nằm trong reason sau lý do do người dùng nhập. Chưa có context
ở bản ghi cũ thì giữ nguyên, không suy đoán nó áp dụng cho AFTER.

Lệnh tái hiện từ gốc repo (không chạy thêm Inspector khi 8766 đang hoạt động):

```powershell
# Export/kiểm lại AFTER task 75/76, dùng cơ chế API local đã có.
.\.venv\Scripts\python.exe src/export_independent_after.py
# Intake Hạ BEFORE đã thực hiện; giữ nguyên nếu output trùng, dừng nếu khác.
.\.venv\Scripts\python.exe src/receive_ha_before.py
# Kiểm lại đủ BEFORE/AFTER và ghép primary AFTER chính thức:
.\.venv\Scripts\python.exe src/day22_after.py
.\.venv\Scripts\python.exe -m pytest -o addopts='' -q --junitxml=reports/rounds/tests.xml
$env:OMS_QC_BROWSER = "$env:LOCALAPPDATA\ms-playwright\chromium-1255\chrome-win64\chrome.exe"
node tests/smoke_visual_qc.mjs http://127.0.0.1:8766
```

Exporter AFTER từ chối nếu bản đã lưu khác server hiện tại, không ghi đè seal.
`day22_after.py` tái sử dụng matcher/scorer để thống kê thay đổi XML và bốn phiên
bản; chỉ ghép primary AFTER đủ 20 ảnh sau khi đã bảo toàn Hạ BEFORE và nhận AFTER.
Các output khác nội dung đã có sẽ gây dừng, cần chọn phiên bản riêng rõ ràng.
`receive_ha_before.py` dùng lại script merge/audit/checker, không thay checker.
Báo cáo thật: `reports/before_intake/latest.json`, `reports/rounds/latest.json`,
`reports/rounds/HANDOFF.md`. Không chạy normalize đệ quy trên `work/independent`
vì thư mục có cả BEFORE và AFTER; dùng hai file chỉ định hoặc thư mục AFTER.

Smoke test hiện kỳ vọng cả BEFORE/AFTER đủ 20 OMS và 8 Pose. Bộ test 82 ca đã
chạy đạt, bao gồm intake Hạ AFTER và bảo toàn BEFORE. Bằng chứng lần này ở
`reports/final_handoff/tests.xml` và `inspector-preflight.json`. Smoke trình duyệt
cũ ở `reports/visual_qc/browser-smoke.json` dùng bộ AFTER còn thiếu Hạ, không
chứng minh phiên bản đầy đủ đã qua browser smoke. Lệnh bật lại Inspector sau khi
đổi descriptor bị kiểm duyệt tự động chặn (blocked by policy); cần người dùng chạy
lệnh local ở phần dưới rồi chạy browser smoke. Không báo server đang online khi
chưa xác minh lại. Các bản ghi review cũ vẫn được giữ nguyên.

Đặt mã công cụ hoặc thí nghiệm bonus trong thư mục này nếu nhóm thực hiện. Ghi lệnh chạy, đầu vào và kết quả có thể tái hiện trong báo cáo.

## OMS Visual QC & Agreement Inspector

Công cụ bonus giúp reviewer xem hai lượt gán OMS/Pose trên JPEG gốc của class-b,
đọc bất đồng và tự ghi review. Đây là công cụ hỗ trợ QC: không gán nhãn, không
chỉnh XML, không gọi CVAT, không tự xác nhận bằng chứng hoặc quyết định của reviewer.
Có sử dụng **AI coding agent (OpenAI Codex)** để hỗ trợ lập trình, viết test và
smoke test; người gán/reviewer vẫn chịu trách nhiệm đối chiếu nhãn với ảnh.

### Kiến trúc và dữ liệu

- `visual_qc.py`: Python HTTP server standard library, chỉ bind `127.0.0.1`.
  Đọc manifest, kiểm hash JPEG, kiểm XML bằng công cụ merge và normalize của repo.
  Dùng lại `oms_lab.match.match_boxes`, `iou_pass_threshold`, `score_pose` và
  `pose_scope`; không thay đổi checker chính thức.
- `visual_qc_assets/`: HTML/CSS/JavaScript thuần, vẽ SVG trên JPEG theo kích thước
  manifest. Không dùng CDN, font ngoài, framework, npm package hay inference.
  XML nhỏ nạp một lần; JPEG chỉ đọc khi chọn ảnh, không cache cả bộ ảnh trong RAM.
- Mặc định đọc `work/images.jsonl`, `data/images/`; primary từ `exports/before/`
  khi đã có đủ hai XML, nếu chưa có thì dùng `work/before_partial/`. Independent
  từ `work/independent/`. Seal độc lập được kiểm tra khi có `SHA256SUMS.txt`.
- Đọc `issues.csv` primary/independent ở lượt intake mới nhất. Chỉ tự gắn CSV
  khi hash XML khớp báo cáo intake. Có thể thêm CSV bằng `--issues PATH`;
  CSV bổ sung được đánh dấu `external`, người dùng phải chọn đúng báo cáo nguồn.
- Annotation không ghi ngược ra nguồn. Tiến độ riêng nằm ở
  `work/visual_qc/<dataset_id>/reviews.json`, gắn với fingerprint của XML,
  manifest, cấu hình và CSV checker. Ghi atomic, kiểm revision để tránh hai tab
  âm thầm ghi đè nhau. Đổi nguồn tạo dataset mới, giữ nguyên tiến độ cũ.

Không đưa JPEG, XML lớp/độc lập, progress, ảnh chụp màn hình hoặc tài khoản vào
`src/` hay Git. `work/` và `reports/` đang được Git bỏ qua. Server không có endpoint
upload/XML editing, chỉ trả file static được chỉ định và JPEG đúng tên trong manifest.
Không gửi dữ liệu ra Internet; không cần thêm Docker/WSL, model AI hoặc GPU.

### Chạy local

Từ gốc repo, dùng `.venv` đã cài dependencies của bài:

```powershell
.\.venv\Scripts\python.exe src/visual_qc.py --port 8766
```

Mở **http://127.0.0.1:8766**. Không mở thêm phiên trên 8765; server luôn chỉ
bind loopback, không có lựa chọn bind `0.0.0.0`. Dừng lệnh foreground bằng Ctrl+C.
Server HTTP chạy một luồng để giảm tài nguyên; xử lý ảnh của một reviewer tại một thời điểm.

Có thể chỉ định nguồn khác (primary OMS tự chỉ định cần đủ 20 ảnh đúng class-b):

```powershell
.\.venv\Scripts\python.exe src/visual_qc.py --primary-oms exports/before/oms.xml --primary-pose exports/before/pose.xml --issues reports/before/issues.csv
```

Nếu Hạ chưa gửi XML, primary OMS wb11–wb20 hiển thị **pending**, không phải zero
annotation. Independent OMS wb20 hiển thị **ngoài phạm vi**, không bị tính là thiếu.
XML mất ảnh trong phạm vi đã nhận, trùng ảnh hoặc sai kích thước bị từ chối khi nạp.
Khi Hạ gửi: chạy intake ở phần dưới, rồi khởi động lại Inspector để đọc bộ nguồn mới.
Nếu file nguồn đổi khi server đang chạy, server báo dừng đối chiếu/lưu mới và yêu cầu
khởi động lại; không trộn annotation mới với review của fingerprint cũ.

### Cách reviewer sử dụng

1. Chọn ảnh ở cột trái. Xem badge phạm vi cho từng bản OMS/Pose.
2. Chọn **Primary**, **Independent**, **Overlay** hoặc **Side by side**.
   Box có màu theo lớp; Independent nét đứt, Primary nét liền. Pose Primary màu vàng,
   Independent màu cyan. Có bật/tắt box, pose, ID điểm và zoom 100–250%.
3. Bấm annotation để xem thuộc tính; đọc bảng OMS, Pose và checker bên dưới ảnh.
   Điểm visible là chấm đặc; occluded là hình thoi; outside không vẽ điểm hoặc
   đường nối, chỉ xuất hiện trong bảng/trạng thái. ID chẵn 2–16 là phải ảnh,
   ID lẻ 3–17 là trái ảnh; mũi ID 1. Không lật ảnh hoặc tự đổi ID.
4. OMS dùng ghép one-to-one chính thức IoU ≥0,50, kể cả khi khác lớp. Báo ngưỡng
   theo cạnh ngắn của cả hai bản: 0,70 cho [20,50), 0,85 từ 50 px, dưới 20 px N/A.
   Báo unmatched ở mỗi bản, label, seat, age, belt, can_review, occluded và tọa độ.
   Unmatched chỉ là bất đồng giữa hai lượt, chưa phải lỗi đã xác nhận.
5. Pose chỉ ghép **cùng ảnh và cùng seat hợp lệ**, mỗi bên đúng một skeleton,
   không có nhiều person cùng seat. Nếu có nhiều người/skeleton cùng ghế
   (kể cả người lớn bế trẻ), công cụ cảnh báo và **không tự chọn cặp**.
   Khác seat cũng để chưa ghép. Đây là cách ghép bảo thủ; người review phải
   quan sát và xác nhận người tương ứng, không coi seat là định danh tuyệt đối.
6. Bảng từng ID cho biết trạng thái, x/y, Δx/Δy và khoảng cách Euclidean để tham khảo.
   Ngưỡng chính thức áp dụng **theo từng trục**, visible ±5 px, occluded ±20 px,
   theo trạng thái từng bên. Outside không tham gia khoảng cách/tọa độ; khác
   visibility vẫn được báo. Score chính thức được tính hai chiều trong API;
   giao diện ghi rõ chiều tham chiếu và denominator. Agreement/PCK giữa hai lượt
   không phải accuracy đối với gold.
7. Chọn vấn đề hoặc bấm annotation, nhập mô tả, nhận xét, **tự chọn** trạng thái,
   nhập lý do/bằng chứng thực sự đã xem và tên reviewer. Bấm **Lưu review của tôi**.
   Không có mặc định confirmed/fixed; server từ chối record thiếu lý do/reviewer.
8. Mở bản ghi đã lưu để sửa chính bản ghi đó hoặc chọn **Bản ghi mới**. Nội dung
   chưa lưu có cảnh báo khi chuyển ảnh/đóng trang. Tiến độ tự đọc lại khi mở cùng bộ nguồn.
9. Chọn **Xuất review_log.csv** để tải CSV UTF-8 đúng năm cột của giảng viên:
   `image,issue,status,reason,reviewer`. Nhận xét riêng được nối vào `reason`,
   giữ đúng schema; trạng thái chỉ là `open`, `confirmed`, `ignored`, `fixed`.
   Export chỉ chứa các bản ghi người dùng đã lưu, không tự thêm issue hoặc bằng chứng.
   File tải về không tự ghi đè `qc/review_log.csv`; reviewer kiểm lại rồi tự bàn giao.

`fixed` là ghi nhận của reviewer rằng đã kiểm việc sửa ở luồng gán nhãn khác;
Inspector không sửa annotation khi chọn trạng thái đó. Khi thay XML/fingerprint,
các quyết định trước không tự áp sang bản mới; tiến độ cũ vẫn nằm trong thư mục dataset cũ.

### Test và smoke test

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts='' -q --junitxml=reports/visual_qc/tests.xml
node --check src/visual_qc_assets/app.js
```

Test unit/integration dùng fixture tổng hợp trong thư mục tạm của pytest, không
ghi review thử vào dữ liệu thực. Có kiểm matching đúng/sai/unmatched, thuộc tính,
seat khác/seat trùng, visible/occluded/outside, XML thiếu/trùng/sai kích thước,
seal nguồn, progress qua lần mở lại, revision conflict và CSV bằng validator thật
của giảng viên. Test HTTP kiểm bind loopback, từ chối origin ngoài và path traversal.

Smoke trình duyệt trên dữ liệu thực đã nhận, dùng Node 22+ và Chromium/Edge có sẵn
(không tải browser/package mới):

```powershell
$env:OMS_QC_BROWSER = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
node tests/smoke_visual_qc.mjs http://127.0.0.1:8765
```

Smoke mặc định kiểm trạng thái hiện tại **chưa có Hạ** (10 OMS pending), bốn chế độ,
ảnh wb08/wb03/wb13/wb20, cảnh báo seat trùng, outside không vẽ và CSV header.
Chỉ GET, không gửi quyết định review vào server thật. Kiểm hash XML/tiến độ trước–sau,
không có request trang ra ngoài hoặc exception JS. Screenshot và kết quả thật nằm
trong `reports/visual_qc/`; không commit các screenshot có ảnh lớp. Nếu đã nhận Hạ,
cần cập nhật kỳ vọng smoke cho bộ nguồn mới, không sửa dữ liệu để làm test pass.

### Giới hạn cần hiển thị và hiểu đúng

**Independent không phải gold. Agreement không phải accuracy. Checker sạch không
chứng minh nhãn đúng. Reviewer phải quan sát ảnh và quyết định.**

Công cụ không phát hiện hết người/đồ vật bị bỏ sót, không xác định age/belt từ ảnh,
không chấm IoU với gold, không chọn nhãn thắng và không quyết định Release/Hold/Rework.
Ghép pose bảo thủ có thể để lại cặp chưa ghép khi seat sai hoặc nhiều người cùng ghế;
đó là hàng chờ review, không phải lỗi đã xác nhận. Máy chủ dành cho local một người,
không phải dịch vụ nhiều người dùng hoặc nơi lưu dữ liệu public.

## Thu nhận và ghép BEFORE của nhóm 47

Từ gốc repo dùng môi trường đã cài dependencies:

```powershell
.\.venv\Scripts\python.exe src/day22_before.py
```

Script tìm đúng tên trong Downloads, copy vào `work/inbox/before/`, kiểm SHA-256
file gốc/bản copy và seal của Hải. Có thể chỉ định Downloads khác bằng
`--downloads "D:\thu_muc_nhan"`. Không gọi CVAT hoặc Docker.

| File | Phạm vi class-b |
|---|---|
| `DUONG_oms_before.xml` | wb01–wb05 |
| `DUONG_pose_before.xml` | wb01, wb03, wb04, wb05 |
| `HUNG_oms_before.xml` | wb06–wb10 |
| `HUNG_pose_before.xml` | wb08, wb09, wb13, wb20 |
| `HA_oms_before.xml` | wb11–wb20 |

Khi thiếu Hạ, chỉ ghi `work/before_partial/oms.xml` (10 ảnh) và `pose.xml` (8 ảnh),
không tạo BEFORE chính thức. Khi Hạ gửi file vào Downloads, chạy lại cùng lệnh:
script kiểm đủ năm file, rồi ghi `exports/before/oms.xml` (20 ảnh) và `pose.xml`
(8 ảnh). Bản này vẫn là BEFORE, chưa phải kết quả sau review hay hồ sơ nộp hoàn chỉnh.
Khi có XML Hạ hợp lệ, lượt chạy đó cũng bổ sung so sánh OMS Hạ–Hải trên
wb11, wb13, wb15, wb17; không giữ trạng thái chờ cho những ảnh đã nhận.

`merge_cvat.py` ghép theo tên và thứ tự manifest; kiểm scope, ảnh thiếu/trùng,
kích thước, lớp, thuộc tính và 17 ID skeleton. Chỉ bỏ metadata và đánh lại image ID;
giữ nguyên cây annotation, chuỗi tọa độ, cờ, group ID và source. Không sửa nhãn.
Metadata gốc đã bỏ thì chỉ xác minh schema annotation, không khẳng định cấu hình
Label Editor gốc. Metadata khác cấu hình được báo trong `metadata_notes`.

File nguồn và output đã có nội dung khác đều được giữ nguyên: script dừng thay vì
ghi đè. Nếu chạy lại cùng input/output giống hệt, script chỉ kiểm lại, không ghi lại XML.
Không đưa XML độc lập của Hải vào merge bài chính. Giữ source inbox và seal trước review.

Mỗi lượt chạy có thư mục riêng trong `reports/before_intake/`; đọc
`reports/before_intake/latest.json` để tìm lượt mới nhất. Báo cáo có SHA nguồn,
audit schema/phạm vi, checker chính thức theo từng file, tổng hợp thành viên/ảnh,
và danh sách việc cần xem thủ công. `commands.json` lưu lệnh, exit code và output thật.
`manual-review.csv` là hàng chờ, không phải phiếu QC hay quyết định của reviewer.

`compare_independent.py` dùng hàm ghép box chính thức (IoU ≥0,5, ghép cả khi khác lớp)
và ngưỡng IoU theo kích thước ở cả hai phía. Pose dùng `score_pose` chính thức hai chiều:
±5 px visible, ±20 px occluded theo từng trục; outside không chấm tọa độ.
Repo không quy định ghép skeleton, nên công cụ chỉ đề xuất cặp hình học để reviewer
xác nhận; không dùng seat để loại mất bất đồng seat. Báo từng ID điểm, trạng thái,
tọa độ, độ lệch và ngưỡng. Hùng và Hải đều không phải gold; không tính kết luận
Release/Hold/Rework hoặc tự chọn nhãn đúng. Các XML Hạ chưa nhận vẫn được ghi là chờ.

Test bằng fixture tổng hợp trong thư mục tạm của pytest, không sửa dữ liệu lab:

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts='' -q --junitxml=reports/before_intake/tests.xml
```

Các test mới kiểm bảo toàn tọa độ/cờ/group ID, 17 điểm, thiếu/trùng/sai phạm vi,
sai kích thước/schema, XML không an toàn, chống ghi đè, ghép khác frame ID,
ngưỡng so sánh hai chiều và luồng thiếu Hạ → đủ Hạ bằng normalize/checker thật.
Công cụ bổ sung được hỗ trợ viết bằng AI; dùng lại mã checker, matcher, schema và
pose scorer của chính repo; người gán/reviewer chịu trách nhiệm đối chiếu ảnh.
