# Báo cáo cá nhân Day 22 OMS

Lê Trần Phi Hùng — 2A202603353 — B — hung-1503 — nhóm 47, L2, class-b.
Nội dung dựa trên XML thực tế và xác nhận QC của Phạm Hải cùng nhóm.

## Phần việc phụ trách

OMS wb06–wb10, Pose wb08,09,13,20. Đã nhận đủ BEFORE/AFTER.
Mỗi lượt checker: 0 ERROR, 1 REVIEW; 9 box OMS và 5 skeleton Pose.

## Đóng góp và kiểm chéo

Hải cho biết Hùng và Hải đã review chéo; nhóm trao đổi miệng, không lập ghi chú.
OMS AFTER ban đầu giống byte BEFORE; bản mới r02 đổi child_seat/S3 wb08
occluded true→false theo yêu cầu Phạm Hải. Pose có 23 ID thay đổi trên 3 skeleton; 22 thay đổi
tọa độ và 10 thay đổi cờ, hai nhóm có giao nhau. Không suy ra lý do từng thay đổi.
So với Hải trên wb08,13,20, còn 22/68 ID bị gắn cờ; wb08/S5 ID3 khác
occluded/visible, ID5 khác occluded/outside. Cần cùng nhìn ảnh xác nhận, không
coi independent là gold hoặc coi mọi điểm thay đổi là đã sửa đúng.

## Bằng chứng

`work/inbox/before/HUNG_*_before.xml`, `work/inbox/after/HUNG_*_after.xml`;
`reports/rounds/latest.json` dẫn đến `four-keypoints.csv`, `four-box-fields.csv`,
`annotation-changes.csv`. Bản OMS r02 đã khớp cờ occluded của child_seat/S3 wb08 với Hải;
không dùng independent làm gold.
Đã cập nhật review log với xác nhận hiện tại của Phạm Hải; không hồi dựng lý do lịch sử từng vấn đề và chưa xác nhận Release.
