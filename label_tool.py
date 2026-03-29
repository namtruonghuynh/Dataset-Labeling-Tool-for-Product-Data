import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from PIL import Image, ImageTk
import json
import csv
import os
import re
import mysql.connector
from datetime import datetime

# Kết nối đến MySQL
IMAGE_FOLDER = "images"
JSON_FILE = "data.json"
CSV_FILE = "output.csv"
ERROR_LOG = "error_log.txt"
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': 'Truong@2006',
    'database': 'labelling_db'
}
ALLOWED_EXPIRY_WORDS = {"không thời hạn", "vinh vien", "vĩnh viễn", "n/a", "bo trong", "bỏ trống", ""}

def parse_date_or_none(s: str):
    if not s: 
        return None
    s_norm = s.strip().lower()
    if s_norm in ALLOWED_EXPIRY_WORDS:
        return None
    fmts = ["%d/%m/%Y","%d-%m-%Y","%Y/%m","%Y-%m","%m/%Y","%m-%Y","%Y"]
    for f in fmts:
        try:
            dt = datetime.strptime(s_norm, f)
            if f == "%Y":
                return dt.strftime("%Y-01-01")
            if f in ("%m/%Y","%m-%Y","%Y/%m","%Y-%m"):
                return dt.strftime("%Y-%m-01")
            return dt.strftime("%Y-%m-%d")
        except:
            pass
    return None

_phone_re = re.compile(r"^\+?\d[\d\s\-]{6,}$")

def valid_phone(s: str) -> bool:
    if not s:
        return True  # cho phép bỏ trống
    s = s.strip()
    # check regex và độ dài 8–15 số
    digits = re.sub(r"\D", "", s)  # bỏ dấu +, -, khoảng trắng
    return bool(_phone_re.match(s)) and 8 <= len(digits) <= 15


def validate_and_normalize(form):
    for k in ("manufacturer_phone","importer_phone"):
        if not valid_phone(form.get(k, "")):
            raise ValueError(f"SĐT không hợp lệ: {k}")

    prod_raw = form.get("production_date","").strip()
    exp_raw  = form.get("expiry_date","").strip()
    prod_db  = parse_date_or_none(prod_raw)
    exp_db   = parse_date_or_none(exp_raw)

    if prod_db and exp_db:
        if datetime.strptime(exp_db, "%Y-%m-%d") < datetime.strptime(prod_db, "%Y-%m-%d"):
            raise ValueError("HSD không được trước NSX")

    json_data = form.copy()
    db_data = form.copy()
    db_data["production_date"] = prod_db
    db_data["expiry_date"] = exp_db
    return json_data, db_data


# Danh sách ảnh
def save_to_db(data):
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
        sql = """
            INSERT INTO product_labels 
            (image_name, image_path, product_name, manufacturer_name, manufacturer_address, manufacturer_phone,
            importer_name, importer_address, importer_phone, production_date, expiry_date, product_type)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """
        val = (
            data['image_name'],
            data['image_path'],
            data['product_name'],
            data['manufacturer']['company_name'],
            data['manufacturer']['address'],
            data['manufacturer']['phone'],
            data['importer']['company_name'],
            data['importer']['address'],
            data['importer']['phone'],
            data['production_date'],
            data['expiry_date'],
            data['product_type']
        )
        cursor.execute(sql, val)
        conn.commit()
        conn.close()
    except Exception as e:
        with open(ERROR_LOG, "a") as f:
            f.write(f"[DB ERROR] {str(e)}\n")

# Xuất file JSON
def load_json():
    if os.path.exists(JSON_FILE):
        with open(JSON_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def save_json(data_list):
    with open(JSON_FILE, "w", encoding="utf-8") as f:
        json.dump(data_list, f, indent=2, ensure_ascii=False)

# Xuất file CSV
def export_csv(data_list):
    try:
        with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "image_name", "image_path", "product_name",
                "manufacturer_company", "manufacturer_address", "manufacturer_phone",
                "importer_company", "importer_address", "importer_phone",
                "production_date", "expiry_date", "product_type"
            ])
            for d in data_list:
                writer.writerow([
                    d['image_name'],
                    d['image_path'],
                    d['product_name'],
                    d['manufacturer']['company_name'],
                    d['manufacturer']['address'],
                    d['manufacturer']['phone'],
                    d['importer']['company_name'],
                    d['importer']['address'],
                    d['importer']['phone'],
                    d['production_date'],
                    d['expiry_date'],
                    d['product_type']
                ])
    except Exception as e:
        with open(ERROR_LOG, "a") as f:
            f.write(f"[CSV ERROR] {str(e)}\n")

# TOOL gán nhãn
class LabelTool:
    def __init__(self, master):
        self.master = master
        master.title("GÁN NHÃN ẢNH SẢN PHẨM")
        
        self.db_conn = None

        # Load dữ liệu JSON trước
        if os.path.exists(JSON_FILE):
            with open(JSON_FILE, "r", encoding="utf-8") as f:
                try:
                    self.data_list = json.load(f)
                except:
                    self.data_list = []
        else:
            self.data_list = []

        # Load và sắp xếp danh sách ảnh
        self.image_files = [
            f for f in os.listdir(IMAGE_FOLDER) 
            if f.lower().endswith(("jpg", "jpeg", "png", "heic"))
        ]
        self.image_files.sort()

        # Xác định ảnh đầu tiên chưa gán nhãn
        self.current_index = self.find_first_unlabeled_index()

        # Giao diện scroll
        self.scroll = tk.Canvas(master)
        self.scroll.pack(side="left", fill="both", expand=True)
        self.vbar = ttk.Scrollbar(master, orient="vertical", command=self.scroll.yview)
        self.vbar.pack(side="right", fill="y")
        self.scroll.configure(yscrollcommand=self.vbar.set)

        self.frame = tk.Frame(self.scroll)
        self.scroll.create_window((0, 0), window=self.frame, anchor="nw")
        self.frame.bind("<Configure>", lambda e: self.scroll.configure(scrollregion=self.scroll.bbox("all")))

        self.img_label = tk.Label(self.frame)
        self.img_label.grid(row=0, column=0, columnspan=2)

        # Nhập liệu
        self.entries = {}
        fields = [
            ("Tên sản phẩm", "product_name"),
            ("Tên công ty sản xuất", "manufacturer_company"),
            ("Địa chỉ công ty", "manufacturer_address"),
            ("SĐT công ty", "manufacturer_phone"),
            ("Tên công ty nhập khẩu", "importer_company"),
            ("Địa chỉ nhập khẩu", "importer_address"),
            ("SĐT nhập khẩu", "importer_phone"),
            ("Ngày sản xuất", "production_date"),
            ("Hạn sử dụng", "expiry_date"),
            ("Loại sản phẩm", "product_type")
        ]
        for idx, (label, key) in enumerate(fields):
            tk.Label(self.frame, text=label).grid(row=idx+1, column=0, sticky="w")
            entry = tk.Entry(self.frame, width=50)
            entry.grid(row=idx+1, column=1)
            self.entries[key] = entry

        self.progress = tk.Label(self.frame, text="")
        self.progress.grid(row=20, column=0, columnspan=2)

        tk.Button(self.frame, text="Lưu", command=self.save).grid(row=21, column=0)
        tk.Button(self.frame, text="Tiếp theo ->", command=self.next_image).grid(row=21, column=1)
        tk.Button(self.frame, text="Xuất CSV", command=lambda: export_csv(self.data_list)).grid(row=22, column=0, columnspan=2)
        # Thêm nút xem thông tin
        tk.Button(self.frame, text="Xem thông tin", command=self.show_current_info).grid(row=23, column=0, columnspan=2)

        # Thêm combobox filter loại sản phẩm
        tk.Label(self.frame, text="Lọc theo loại sản phẩm").grid(row=24, column=0, sticky="w")

        # Lấy danh sách loại từ dữ liệu cũ (nếu có)
        types = sorted({d.get("product_type", "") for d in self.data_list if d.get("product_type")})
        types = ["Tất cả"] + types

        self.filter_var = tk.StringVar()
        self.filter_combo = ttk.Combobox(self.frame, textvariable=self.filter_var, values=types, state="readonly")
        self.filter_combo.grid(row=24, column=1, sticky="w")
        self.filter_combo.current(0)  # mặc định "Tất cả"
        self.filter_combo.bind("<<ComboboxSelected>>", self.apply_filter)

        # Hiển thị ảnh đầu tiên
        self.show_image()

    def find_first_unlabeled_index(self):
    # Lấy danh sách ảnh đã gán nhãn (tên file chuẩn, chữ thường)
        labeled_images = set()

        for d in self.data_list:
            if "image_name" in d and d["image_name"]:
                labeled_images.add(os.path.basename(d["image_name"]).lower())
            elif "image_path" in d and d["image_path"]:
                labeled_images.add(os.path.basename(d["image_path"]).lower())

    # Tìm ảnh đầu tiên chưa gán nhãn
        for idx, img_name in enumerate(self.image_files):
            if img_name.lower() not in labeled_images:
                return idx

        return 0


    def show_image(self):
        if self.current_index >= len(self.image_files):
            messagebox.showinfo("Thông báo", "Hoàn thành hết rồi!")
            return

        img_path = os.path.join(IMAGE_FOLDER, self.image_files[self.current_index])
        img = Image.open(img_path)
        img.thumbnail((600,600))
        self.tkimg = ImageTk.PhotoImage(img)
        self.img_label.configure(image=self.tkimg)

        percent = (self.current_index+1)/len(self.image_files)*100
        self.progress.config(text=f"Ảnh {self.current_index+1}/{len(self.image_files)} ({percent:.1f}%)")

    def save(self):
        name = self.image_files[self.current_index]

        # Thu thập dữ liệu từ form
        form_data = {
            "image_name": name,
            "image_path": os.path.join(IMAGE_FOLDER, name),
            "manufacturer": {
                "company_name": self.entries['manufacturer_company'].get().strip(),
                "address": self.entries['manufacturer_address'].get().strip(),
                "phone": self.entries['manufacturer_phone'].get().strip()
            },
            "importer": {
                "company_name": self.entries['importer_company'].get().strip(),
                "address": self.entries['importer_address'].get().strip(),
                "phone": self.entries['importer_phone'].get().strip()
            },
            "product_name": self.entries['product_name'].get().strip(),
            "production_date": self.entries['production_date'].get().strip(),
            "expiry_date": self.entries['expiry_date'].get().strip(),
            "product_type": self.entries['product_type'].get().strip()
        }

        # Validate bằng hàm chung
        try:
            json_data, db_data = validate_and_normalize(form_data)
        except ValueError as e:
            messagebox.showerror("Lỗi", str(e))
            return

        # Nếu hợp lệ thì lưu
        self.data_list.append(json_data)
        save_json(self.data_list)
        save_to_db(db_data)

        messagebox.showinfo("OK", "Đã lưu thành công")



    def next_image(self):
        if self.current_index < len(self.image_files) - 1:
            self.current_index += 1
            self.show_image()
        else:
            messagebox.showinfo("Hết ảnh", "Bạn đã gán nhãn hết tất cả ảnh!")

    def apply_filter(self, event=None):
        selected_type = self.filter_var.get()
        if selected_type == "Tất cả":
            self.image_files = [f for f in os.listdir(IMAGE_FOLDER) if f.lower().endswith(("jpg","jpeg","png","heic"))]
        else:
            # lọc theo loại trong data_list
            labeled = [d["image_name"] for d in self.data_list if d.get("product_type") == selected_type]
            self.image_files = [f for f in os.listdir(IMAGE_FOLDER) if f in labeled]

        self.image_files.sort()
        self.current_index = 0
        self.show_image()

    def show_current_info(self):
        if self.current_index < 0 or self.current_index >= len(self.image_files):
            return

        name = self.image_files[self.current_index]

        # tìm dữ liệu theo image_name
        data = next((item for item in self.data_list if item["image_name"] == name), None)
        if not data:
            messagebox.showwarning("Thông tin", "Chưa có thông tin cho ảnh này")
            return

        # format chuỗi thông tin đầy đủ
        info = f"""
Tên sản phẩm: {data.get('product_name','')}
Loại sản phẩm: {data.get('product_type','')}

 Nhà sản xuất 
Tên công ty: {data['manufacturer'].get('company_name','')}
Địa chỉ: {data['manufacturer'].get('address','')}
SĐT: {data['manufacturer'].get('phone','')}

 Nhà nhập khẩu 
Tên công ty: {data['importer'].get('company_name','')}
Địa chỉ: {data['importer'].get('address','')}
SĐT: {data['importer'].get('phone','')}

Ngày sản xuất: {data.get('production_date','')}
Hạn sử dụng: {data.get('expiry_date','')}
Đường dẫn ảnh: {data.get('image_path','')}
"""

        messagebox.showinfo("Thông tin sản phẩm", info)




#Chạy tool
if __name__ == "__main__":
    root = tk.Tk()
    app = LabelTool(root)
    root.mainloop()


