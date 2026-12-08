# Báo cáo cá nhân Day 22 OMS

Nguyễn Nhật Hạ — 2A202603325 — C — hanguyen1406 — nhóm 47, L2, class-b.
Nội dung dựa trên XML thực tế và xác nhận QC của Phạm Hải cùng nhóm.

## Phần việc phụ trách

OMS wb11–wb20. Đã nhận đủ BEFORE/AFTER, tương ứng 22 và 24 box.
Checker BEFORE: 0 ERROR, 4 REVIEW; AFTER: 0 ERROR, 5 REVIEW; bản cập nhật bật can_review ở wb13,18,20 nên các
REVIEW đó chuyển thành R_PENDING.

## Đóng góp và kiểm chéo

Hải xác nhận Hạ đã review và gửi AFTER; nhóm tự QC và trao đổi miệng, không ghi
nhận xét từng vấn đề. XML có 9 box ghép được thay đổi và 2 box ở AFTER chưa có
đối ứng BEFORE: person child/S3 wb13, child_seat wb15. Không tự suy ra lý do.
Đối chiếu independent BEFORE dùng đúng bản Hải đã khóa; AFTER của Hải chỉ là
bằng chứng bổ sung. Đã sửa can_review person trẻ wb13,18,20 trong HA_oms_after (1).xml.
Phạm Hải chốt child_seat wb15 là S5; bản HA_oms_after (2).xml đã sửa đúng S5.
Ghế bên phải wb20 cũng đổi S3→S5, hai ghế còn S3 và S5. Reviewer xác nhận đã
hướng dẫn sửa; đối chiếu XML trước khi ghi fixed, không thay nhãn bằng công cụ.
Các thay đổi occluded ở wb12,14 thuộc phạm vi QC7 do Phạm Hải xác nhận.

## Bằng chứng

`work/inbox/before/HA_oms_before.xml`; AFTER cũ vẫn giữ nguyên, bản cập nhật
được lưu dưới `work/inbox/after/revisions/c21eb2a3842600ca9577f16d963a02d15ed89c2625e0497df38f6722d15ebbe1/HA_oms_after.xml`;
`reports/rounds/latest.json` dẫn đến `ha-hai-before.csv`, `ha-hai-after.csv` và
`annotation-changes.csv`. Bản BEFORE và file Downloads được bảo toàn bằng SHA-256.
Đã cập nhật review log với xác nhận hiện tại của Phạm Hải; không hồi dựng lý do lịch sử từng vấn đề, 8 mục QC đã được Phạm Hải xác nhận yes, còn các ngoại lệ nhãn ghi trong log;
chưa xác nhận Release.
