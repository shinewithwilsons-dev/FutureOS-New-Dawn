#!/bin/bash
# Real filesystems in small image files: ext4 (full disk), FAT (a USB stick), btrfs (instant copies). Needs sudo.
set -u; PATH=$PATH:/usr/sbin:/sbin; FC=$(realpath "$1"); W=$(mktemp -d "$PWD/disks.XXXX"); cd "$W"; bad=0
ok() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', wanted '$3'"; bad=1; fi; }
for f in ext4 vfat btrfs; do
  S=150M; [ $f = btrfs ] && S=400M; truncate -s $S $f.img; mkdir $f
  case $f in ext4) mkfs.ext4 -q -m0 $f.img;; vfat) sudo mkfs.vfat $f.img >/dev/null;; btrfs) sudo mkfs.btrfs -q $f.img;; esac
  O=loop; [ $f = vfat ] && O=loop,uid=$(id -u); sudo mount -o $O $f.img $f && { [ $f = vfat ] || sudo chown "$USER" $f; }
done
mkdir src; for i in $(seq 200); do head -c $((i*700)) /dev/urandom >src/f$i; done; head -c 60000000 /dev/urandom >src/big
$FC src ext4; ok "ext4 copy" $? 0; diff -r src ext4/src && echo "ok   ext4 same"
$FC src/big ext4/2; ok "ext4 second big" $? 0; $FC src/big ext4/3 2>/dev/null; ok "ext4 full" $? 4; ok "ext4 nothing left behind" "$(ls ext4 | tr '\n' ' ')" "2 lost+found src "
$FC src vfat 2>msg; ok "FAT copy" $? 0; diff -r src vfat/src && echo "ok   FAT same"; cat msg
ln -s f1 src/link; $FC src vfat/again 2>msg; ok "FAT link is reported" $? 1; cat msg; rm src/link
$FC src btrfs; ok "btrfs copy" $? 0; sync; a=$(df --output=used -k btrfs | tail -1)
S=$(date +%s%N); $FC btrfs/src btrfs/clone; ok "btrfs clone" $? 0; echo "     clone took $((($(date +%s%N)-S)/1000000)) ms"; sync; b=$(df --output=used -k btrfs | tail -1)
[ $((b-a)) -lt 5000 ]; ok "btrfs clone takes no space ($((b-a)) KB)" $? 0; diff -r src btrfs/clone && echo "ok   btrfs same"
for f in ext4 vfat btrfs; do sudo umount "$W/$f"; done; cd ..; rm -r "$W"; exit $bad
