# Báo cáo nhóm Day 22 OMS

## Seat map và bộ dữ liệu

Nhóm 47, L2, ca chiều class-b, 20 ảnh d22_wb01–d22_wb20, kích thước 960×640.
Pose có 8 ảnh wb01,03,04,05,08,09,13,20. Manifest tại
`qc/pack_manifest.jsonl`; đã đối chiếu tên, kích thước và SHA ảnh gốc.
Camera Zoe hàng sau: S3 trái ảnh, S4 giữa, S5 phải ảnh; S1/S2 không quan sát được.
Seat dựa vào vị trí hông, không dựa vào đầu/tay. Nguồn SVIRO/DFKI,
CC BY-NC-SA 4.0; xem [giấy phép](../../data/licenses/SVIRO.md).
Không đưa JPEG lớp hoặc independent XML vào hồ sơ public.
Chưa có ghi chú chứng minh đã hoàn thành 4 ảnh calibration.

## Before/after và ca khó

BEFORE chính thức có 20 ảnh OMS/39 box, 8 ảnh Pose/10 skeleton. AFTER có 20 ảnh
OMS/41 box, 8 ảnh Pose/10 skeleton; mỗi skeleton đủ 17 ID. Nguồn từng thành viên
được copy và ghi SHA; independent BEFORE của Hải được giữ riêng, không ghép vào primary.

Checker chính thức: BEFORE 0 ERROR/7 REVIEW, AFTER 0 ERROR/8 REVIEW. `compare`
chính thức chỉ tổng hợp hai summary, không chấm mức đúng theo ảnh và không so gold.
HA bản cập nhật không còn R_CHILD_REVIEW_FLAG, tám REVIEW đều R_PENDING.
Báo cáo local: `reports/before/`, `reports/after/`, `reports/compare/`.

Dương đổi can_review của person trẻ wb04/wb05 và đổi seat một skeleton wb03 từ
S3 sang S5. Hùng đổi occluded child_seat/S3 wb08 true→false ở bản OMS r02, đổi 23 ID keypoint; Hải giữ nguyên OMS, đổi 8 ID.
Hạ có 9 box ghép được thay đổi thuộc tính/cờ/tọa độ và 2 box chưa có đối ứng ở
BEFORE: person child/S3 wb13 và child_seat wb15. Bản Hạ mới nhất đã sửa
child_seat wb15 thành S5 và ghế bên phải wb20 thành S5 theo kết luận của Hải.
Không tự coi thêm box là sửa đúng.

Hạ–Hải ban đầu: 9 cặp box và 2 unmatched; sau sửa: 11 cặp, không còn unmatched,
bản HA_oms_after (1).xml bật can_review tại wb13,18,20; bản (2) tiếp tục sửa seat
child_seat wb15/wb20. Cả 11 cặp vẫn khác tọa độ biên; khác biệt thuộc tính nêu
trước đó đã được xử lý theo kết luận nhóm. Bản AFTER trước cập nhật được lưu riêng.
Hùng–Hải Pose: 43/68 ID bị gắn cờ ban đầu, còn 22/68 sau sửa; 21 ID không còn
bị gắn cờ, 0 bất đồng mới. Còn 2 bất đồng trạng thái ở wb08/S5 ID3 và ID5.
Ghép skeleton là đề xuất cần xác nhận đúng người; không coi đồng thuận là accuracy.

Theo Hải, nhóm tự QC rồi trao đổi miệng và sửa, không có ghi chú từng vấn đề.
Phạm Hải sau đó xác nhận chốt cùng cả nhóm: 8 mục QC đều yes, Pose đã đối chiếu
và sửa theo bản AFTER. Review log ghi đúng xác nhận hiện tại, không suy ra lý do
lịch sử từng điểm; 22/68 ID khác nhau vẫn được lưu để truy vết. Chưa có bằng chứng riêng để kết luận mọi person
đủ scope đã có pose; cần quan sát ảnh và ghi lý do cho trường hợp chưa đủ căn cứ.

## QC và quyết định bàn giao

[Phiếu QC](../../qc/qc_form.csv) đã điền 8 câu yes theo xác nhận trực tiếp của
Phạm Hải cùng nhóm. [Review log](../../qc/review_log.csv) ghi reviewer Phạm Hải,
phân biệt sửa đổi đã kiểm trong XML, kết luận của nhóm và bất đồng kỹ thuật còn lưu.
Cụ thể: ba can_review wb13,18,20 đã sửa; tám REVIEW còn lại là R_PENDING.
Ba vấn đề bổ sung đã khớp kết luận nhóm trong XML mới: seat child_seat wb15=S5,
wb20 có hai ghế S3/S5, child_seat/S3 wb08 occluded=false. Review log ghi fixed
sau khi kiểm đúng bản mới Hạ và Hùng. Không tự sửa annotation.

Verify-submission đã đạt exit 0 sau cập nhật cuối; đây là kiểm định dạng/schema,
không phải điểm accuracy hay xác nhận Release. Bản cũ và toàn bộ BEFORE/independent
được giữ nguyên. Pose còn 22/68 ID khác giữa hai bản đã được nhóm xác nhận review;
giữ số liệu để truy vết, không gọi là lỗi đã xác nhận hoặc đã hết bất đồng.
Đề xuất bàn giao: **Hold — chờ Coach đối chiếu gold và duyệt bằng chứng**.
Căn cứ: hồ sơ qua verify, 8 mục QC đã được Phạm Hải xác nhận và các sửa đổi bổ
sung đã khớp XML; tuy nhiên chưa có gold để xác nhận ngưỡng Release, chưa có ghi
chú calibration và bằng chứng riêng về độ đầy đủ Pose. 22/68 ID còn khác giữa
hai bản đã được nhóm review không phải 22 lỗi được xác nhận. Hold ở đây là đề
xuất chờ duyệt hồ sơ, không phải kết quả tính tỷ lệ lỗi 5–10% của grader.
Không có gold ca nên không báo tỷ lệ lỗi, độ chính xác, C2 hay điểm rubric dự
đoán. Coach quyết định cuối; ERROR bằng 0 không chứng minh nhãn đúng.

## Phân công và lệnh chạy lại

Phân công ở [TEAM.md](../../TEAM.md). Các báo cáo cá nhân là bản chuẩn bị từ dữ
liệu thật, cần từng người đọc và xác nhận nhận định/đóng góp trước khi nộp.

```powershell
# Các XML primary cuối đã có trong exports/. Không chạy intake để chọn lại bản cũ.
.\.venv\Scripts\python.exe -m oms_lab normalize --input exports/before --manifest work/images.jsonl --out work/before
.\.venv\Scripts\python.exe -m oms_lab check --input work/before --out reports/before --config config/lab.yaml --fail-on-confirmed-errors
.\.venv\Scripts\python.exe -m oms_lab normalize --input exports/after --manifest work/images.jsonl --out work/after
.\.venv\Scripts\python.exe -m oms_lab check --input work/after --out reports/after --config config/lab.yaml --fail-on-confirmed-errors
.\.venv\Scripts\python.exe -m oms_lab compare --before reports/before --after reports/after --out reports/compare
.\.venv\Scripts\python.exe -m oms_lab strip-metadata
.\.venv\Scripts\python.exe -m oms_lab verify-submission
```

Bonus: OMS Visual QC & Agreement Inspector, mã và hướng dẫn ở
[src/README.md](../../src/README.md), chỉ bind localhost:8766, Python và HTML/CSS/JS,
không inference/GPU/Internet. Có AI coding agent OpenAI Codex hỗ trợ lập trình,
test và tổng hợp kỹ thuật; con người gán nhãn, quan sát ảnh và quyết định QC.
Test và smoke thật được ghi trong `reports/final_handoff/` và
`reports/visual_qc/browser-smoke.json`. Không commit dữ liệu local này.
Lần kiểm bộ đầy đủ: 82 test đạt, preflight Inspector trên dữ liệu thật đạt cho
20 ảnh × 4 tổ hợp BEFORE/AFTER. Browser smoke hiện lưu là lần trước khi có Hạ
AFTER; chưa chạy lại browser smoke bộ đầy đủ vì lệnh bật lại Visual QC bị kiểm
duyệt tự động chặn. Cần bật local bằng lệnh trong src/README.md, rồi chạy smoke;
không coi preflight trong tiến trình là đã kiểm giao diện HTTP đang hoạt động.
Hồ sơ nộp dùng tag `day22-submission` trên fork nhóm. Mỗi thành viên tự nộp cùng
URL fork qua tài khoản LMS cá nhân; việc có commit/tag không xác nhận đã nộp LMS.
