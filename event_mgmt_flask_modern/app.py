# Small Flask app for an event management example.

from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3, os

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-me"
app.config["DATABASE"] = os.path.join(app.root_path, "app.db")

# ---------------- DB Helpers ----------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    db = get_db()
    with app.open_resource("schema.sql", "r") as f:
        db.executescript(f.read())
    # seed admin + categories
    db.execute(
        "INSERT INTO users (name,email,password_hash,role) VALUES (?,?,?,?)",
        ("Admin","admin@example.com", generate_password_hash("admin123"), "admin"),
    )
    for cat in ("Catering","Florist","Decoration","Lighting"):
        db.execute("INSERT INTO categories (name) VALUES (?)",(cat,))
    db.commit()

# --------------- Auth Helpers ----------------
def login_required(roles=None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in first.","warning")
                return redirect(url_for("login"))
            if roles:
                allowed = set(roles if isinstance(roles,(list,tuple,set)) else (roles,))
                if session.get("role") not in allowed:
                    flash("Access denied.","danger")
                    return redirect(url_for("index"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator

# ---------------- Routes ----------------
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"]=user["id"]
            session["role"]=user["role"]
            session["name"]=user["name"]
            if user["role"]=="admin":
                return redirect(url_for("admin_dashboard"))
            if user["role"]=="vendor":
                return redirect(url_for("vendor_dashboard"))
            return redirect(url_for("user_dashboard"))
        flash("Invalid credentials","danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.","info")
    return redirect(url_for("index"))

# -------- Registration --------
@app.route("/register/user", methods=["GET","POST"])
def register_user():
    if request.method=="POST":
        name=request.form["name"]
        email=request.form["email"].strip().lower()
        password=generate_password_hash(request.form["password"])
        db=get_db()
        try:
            db.execute(
                "INSERT INTO users (name,email,password_hash,role) VALUES (?,?,?,?)",
                (name,email,password,"user"),
            )
            db.commit()
            flash("User registered. Please login.","success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already exists.","danger")
    return render_template("register_user.html")

@app.route("/register/vendor", methods=["GET","POST"])
def register_vendor():
    db=get_db()
    cats=db.execute("SELECT * FROM categories").fetchall()
    if request.method=="POST":
        name=request.form["name"]
        email=request.form["email"].strip().lower()
        password=generate_password_hash(request.form["password"])
        category_id=request.form["category_id"]
        try:
            cur = db.execute(
                "INSERT INTO users (name,email,password_hash,role) VALUES (?,?,?,?)",
                (name,email,password,"vendor"),
            )
            user_id=cur.lastrowid
            db.execute("INSERT INTO vendors (user_id,category_id,description) VALUES (?,?,?)",
                       (user_id,category_id,""))
            db.commit()
            flash("Vendor registered. Waiting for admin membership.","success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already exists.","danger")
    return render_template("register_vendor.html", categories=cats)

# --------------- Admin ---------------
@app.route("/admin")
@login_required(roles="admin")
def admin_dashboard():
    return render_template("admin/dashboard.html")

@app.route("/admin/membership")
@login_required(roles="admin")
def admin_membership():
    db=get_db()
    vendors=db.execute("""
        SELECT v.id as vendor_id, u.name as vendor_name, c.name as category,
               COALESCE(m.plan,'None') as plan, COALESCE(m.status,'inactive') as status
        FROM vendors v
        JOIN users u ON u.id=v.user_id
        JOIN categories c ON c.id=v.category_id
        LEFT JOIN memberships m ON m.vendor_id=v.id
        ORDER BY u.name
    """).fetchall()
    return render_template("admin/membership.html", vendors=vendors)

@app.route("/admin/membership/add", methods=["POST"])
@login_required(roles="admin")
def admin_membership_add():
    vendor_id=request.form["vendor_id"]
    plan=request.form["plan"]
    db=get_db()
    db.execute("INSERT INTO memberships (vendor_id, plan, status) VALUES (?,?,?)",
               (vendor_id, plan, "active"))
    db.commit()
    flash("Membership added.","success")
    return redirect(url_for("admin_membership"))

@app.route("/admin/membership/update", methods=["POST"])
@login_required(roles="admin")
def admin_membership_update():
    vendor_id=request.form["vendor_id"]
    plan=request.form["plan"]
    status=request.form["status"]
    db=get_db()
    db.execute("UPDATE memberships SET plan=?, status=? WHERE vendor_id=?",
               (plan,status,vendor_id))
    db.commit()
    flash("Membership updated.","success")
    return redirect(url_for("admin_membership"))

# --------------- Vendor ---------------
@app.route("/vendor")
@login_required(roles="vendor")
def vendor_dashboard():
    return render_template("vendor/dashboard.html")

@app.route("/vendor/items")
@login_required(roles="vendor")
def vendor_items():
    db=get_db()
    vendor_id=db.execute("SELECT id FROM vendors WHERE user_id=?",(session["user_id"],)).fetchone()["id"]
    items=db.execute("SELECT * FROM items WHERE vendor_id=?",(vendor_id,)).fetchall()
    return render_template("vendor/items.html", items=items)

@app.route("/vendor/items/add", methods=["GET","POST"])
@login_required(roles="vendor")
def vendor_items_add():
    if request.method=="POST":
        name=request.form["name"]
        price=float(request.form["price"])
        db=get_db()
        vendor_id=db.execute("SELECT id FROM vendors WHERE user_id=?",(session["user_id"],)).fetchone()["id"]
        db.execute("INSERT INTO items (vendor_id,name,price) VALUES (?,?,?)",(vendor_id,name,price))
        db.commit()
        flash("Item added.","success")
        return redirect(url_for("vendor_items"))
    return render_template("vendor/items_add.html")

@app.route("/vendor/items/delete/<int:item_id>", methods=["POST"])
@login_required(roles="vendor")
def vendor_items_delete(item_id):
    db=get_db()
    vendor_id=db.execute("SELECT id FROM vendors WHERE user_id=?",(session["user_id"],)).fetchone()["id"]
    db.execute("DELETE FROM items WHERE id=? AND vendor_id=?",(item_id,vendor_id))
    db.commit()
    flash("Item deleted.","info")
    return redirect(url_for("vendor_items"))

@app.route("/vendor/status")
@login_required(roles="vendor")
def vendor_status():
    db=get_db()
    vendor_id=db.execute("SELECT id FROM vendors WHERE user_id=?",(session["user_id"],)).fetchone()["id"]
    orders=db.execute("""
        SELECT o.id, o.status, o.total_amount, u.name as user_name, u.email
        FROM orders o JOIN users u ON u.id=o.user_id
        WHERE o.vendor_id=? ORDER BY o.id DESC
    """,(vendor_id,)).fetchall()
    return render_template("vendor/status.html", orders=orders)

@app.route("/vendor/status/update", methods=["POST"])
@login_required(roles="vendor")
def vendor_status_update():
    order_id=request.form["order_id"]
    status=request.form["status"]
    db=get_db()
    db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
    db.commit()
    flash("Order status updated.","success")
    return redirect(url_for("vendor_status"))

# --------------- User ---------------
@app.route("/user")
@login_required(roles="user")
def user_dashboard():
    db=get_db()
    categories=db.execute("SELECT * FROM categories").fetchall()
    return render_template("user/dashboard.html", categories=categories)

@app.route("/user/vendors/<int:category_id>")
@login_required(roles="user")
def user_vendors(category_id):
    db=get_db()
    vendors=db.execute("""
        SELECT v.id, u.name as vendor_name
        FROM vendors v JOIN users u ON u.id=v.user_id
        WHERE v.category_id=?
    """,(category_id,)).fetchall()
    return render_template("user/vendors.html", vendors=vendors)

@app.route("/user/products/<int:vendor_id>")
@login_required(roles="user")
def user_products(vendor_id):
    db=get_db()
    items=db.execute("SELECT * FROM items WHERE vendor_id=?", (vendor_id,)).fetchall()
    vendor=db.execute("SELECT u.name as name FROM vendors v JOIN users u ON u.id=v.user_id WHERE v.id=?", (vendor_id,)).fetchone()
    return render_template("user/products.html", items=items, vendor=vendor, vendor_id=vendor_id)

# --- Cart helpers ---
def _ensure_cart():
    if "cart" not in session:
        session["cart"] = {}
    return session["cart"]

@app.route("/cart/add/<int:item_id>", methods=["POST"])
@login_required(roles="user")
def cart_add(item_id):
    qty=int(request.form.get("qty",1))
    cart=_ensure_cart()
    cart[str(item_id)]=cart.get(str(item_id),0)+qty
    session["cart"]=cart
    flash("Added to cart.","success")
    return redirect(request.referrer or url_for("user_dashboard"))

@app.route("/cart")
@login_required(roles="user")
def cart_view():
    db=get_db()
    cart=_ensure_cart()
    items=[]
    total=0
    for item_id, qty in cart.items():
        it=db.execute("SELECT id,name,price FROM items WHERE id=?", (item_id,)).fetchone()
        if it:
            line=it["price"]*qty
            total+=line
            items.append({"id":it["id"],"name":it["name"],"price":it["price"],"qty":qty,"line_total":line})
    return render_template("user/cart.html", items=items, total=total)

@app.route("/cart/update", methods=["POST"])
@login_required(roles="user")
def cart_update():
    cart=_ensure_cart()
    for k,v in request.form.items():
        if k.startswith("qty_"):
            iid=k.split("_",1)[1]
            cart[iid]=max(0,int(v))
            if cart[iid]==0: del cart[iid]
    session["cart"]=cart
    flash("Cart updated.","success")
    return redirect(url_for("cart_view"))

@app.route("/cart/clear", methods=["POST"])
@login_required(roles="user")
def cart_clear():
    session["cart"]={}
    flash("Cart cleared.","info")
    return redirect(url_for("cart_view"))

@app.route("/checkout", methods=["GET","POST"])
@login_required(roles="user")
def checkout():
    db=get_db()
    cart=_ensure_cart()
    if not cart:
        flash("Your cart is empty.","warning")
        return redirect(url_for("user_dashboard"))
    first_item_id=int(next(iter(cart.keys())))
    vendor=db.execute("SELECT vendor_id FROM items WHERE id=?", (first_item_id,)).fetchone()
    vendor_id=vendor["vendor_id"] if vendor else None

    if request.method=="POST":
        name=request.form["name"]
        email=request.form.get("email","")
        phone=request.form["phone"]
        address=request.form["address"]
        city=request.form["city"]
        state=request.form["state"]
        pincode=request.form["pincode"]
        payment_method=request.form["payment_method"]

        cur=db.execute(
            """INSERT INTO orders (user_id,vendor_id,total_amount,status,payment_method,
                        ship_name,ship_email,ship_phone,ship_address,ship_city,ship_state,ship_pincode)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (session["user_id"],vendor_id,0,"Received",payment_method,
             name,email,phone,address,city,state,pincode)
        )
        order_id=cur.lastrowid

        total=0
        for item_id, qty in cart.items():
            it=db.execute("SELECT id,price FROM items WHERE id=?", (item_id,)).fetchone()
            if it:
                line=it["price"]*qty
                total+=line
                db.execute("INSERT INTO order_items (order_id,item_id,qty,price) VALUES (?,?,?,?)",
                           (order_id, it["id"], qty, it["price"]))
        db.execute("UPDATE orders SET total_amount=? WHERE id=?", (total, order_id))
        db.commit()
        session["cart"]={}
        flash(f"Order placed. ID #{order_id}.","success")
        return redirect(url_for("user_orders"))
    return render_template("user/checkout.html")

@app.route("/user/orders")
@login_required(roles="user")
def user_orders():
    db=get_db()
    orders=db.execute("SELECT id,total_amount,status FROM orders WHERE user_id=? ORDER BY id DESC",
                      (session["user_id"],)).fetchall()
    return render_template("user/orders.html", orders=orders)

# --------------- CLI helper ---------------
@app.cli.command("init-db")
def cli_init_db():
    init_db()
    print("Database initialized. Admin: admin@example.com / admin123")

if __name__ == "__main__":
    if not os.path.exists(app.config["DATABASE"]):
        with app.app_context():
            init_db()
    app.run(debug=True)
