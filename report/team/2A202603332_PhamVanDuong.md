# Báo cáo cá nhân Day 22 OMS

Phạm Văn Dương — 2A202603332 — A — pvd2201 — nhóm 47, L2, class-b.
Nội dung dựa trên XML thực tế và xác nhận QC của Phạm Hải cùng nhóm.

## Phần việc phụ trách

OMS wb01–wb05, Pose wb01,03,04,05. Đã nhận đủ XML BEFORE và AFTER.
Checker mỗi lượt: 0 ERROR, 2 REVIEW; OMS có 8 box, Pose có 5 skeleton.

## Đóng góp và kiểm chéo

Theo thông tin Hải cung cấp, nhóm tự QC và trao đổi miệng để sửa, không ghi log.
XML cho thấy person trẻ/S3 ở wb04,05 đổi can_review false→true; wb03 một skeleton
đổi seat S3→S5, tọa độ không đổi. Đây là thay đổi đo được, cần người gán xác nhận
đúng người và lý do theo ảnh; chưa có ghi chú xác định từng người kiểm chéo.

## Bằng chứng

`work/inbox/before/DUONG_*_before.xml`, `work/inbox/after/DUONG_*_after.xml`;
`reports/rounds/latest.json` trỏ đến `annotation-changes.csv` và checker theo thành viên.
Hai REVIEW sau sửa là R_PENDING, không phải bằng chứng đã QC đúng toàn bộ ảnh.
Chưa tự xác nhận Release hoặc điểm theo gold.
