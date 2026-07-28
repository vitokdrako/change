"""
🔐 Admin Safe (Сейф) — внутрішній фінансовий центр компанії
Доступ: тільки admin
Валюта: UAH
Один загальний сейф для готівки та безготівки
"""
from fastapi import APIRouter, Depends, HTTPException, Header
from sqlalchemy.orm import Session
from sqlalchemy import text
from database_rentalhub import get_rh_db
from datetime import datetime, date
from typing import Optional, List
from pydantic import BaseModel
import os
import jwt

router = APIRouter(prefix="/api/admin/safe", tags=["admin-safe"])

# ============================================================
# AUTH: Тільки admin
# ============================================================

SECRET_KEY = os.getenv("JWT_SECRET_KEY", "your-secret-key-change-in-production")
ALGORITHM = "HS256"


def require_admin(authorization: Optional[str] = Header(None)):
    """Перевірка що користувач є admin"""
    if not authorization:
        raise HTTPException(status_code=401, detail="Необхідна авторизація")
    try:
        token = authorization.replace("Bearer ", "").strip()
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        role = payload.get("role", "")
        if role != "admin":
            raise HTTPException(status_code=403, detail="Доступ тільки для адміністраторів")
        return {
            "user_id": payload.get("user_id"),
            "email": payload.get("email"),
            "name": f"{payload.get('firstname', '')} {payload.get('lastname', '')}".strip() or payload.get("username", "Admin"),
            "role": role
        }
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Токен прострочений")
    except jwt.JWTError:
        raise HTTPException(status_code=401, detail="Невірний токен")


# ============================================================
# MODELS
# ============================================================

class SafeDepositCreate(BaseModel):
    amount: float
    source: str = "manual"  # collection, manual
    description: Optional[str] = None


class SafeExpenseCreate(BaseModel):
    amount: float
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    description: str
    source: str = "budget_expense"


class SafeAdjustmentCreate(BaseModel):
    amount: float  # може бути від'ємним
    description: str


class BudgetCreate(BaseModel):
    name: str
    period: str = "monthly"  # monthly, quarterly, yearly
    year: int
    month: Optional[int] = None
    quarter: Optional[int] = None
    planned_income: float = 0
    planned_expenses: float = 0
    note: Optional[str] = None


class BudgetItemCreate(BaseModel):
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    type: str = "expense"  # income, expense
    planned_amount: float = 0
    limit_amount: Optional[float] = None
    alert_threshold: float = 80.0
    note: Optional[str] = None


# ============================================================
# SAFE: Ensure tables exist
# ============================================================

def _ensure_safe_tables(db: Session):
    """Створити таблиці сейфу якщо не існують"""
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS admin_safe (
            id INT AUTO_INCREMENT PRIMARY KEY,
            balance DECIMAL(14,2) NOT NULL DEFAULT 0.00,
            last_operation_at DATETIME DEFAULT NULL,
            last_updated DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            note TEXT
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """))
    
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS safe_transactions (
            id INT AUTO_INCREMENT PRIMARY KEY,
            type ENUM('deposit', 'withdrawal', 'expense', 'adjustment') NOT NULL,
            amount DECIMAL(14,2) NOT NULL,
            balance_after DECIMAL(14,2) NOT NULL,
            source VARCHAR(50) DEFAULT NULL,
            category_id INT DEFAULT NULL,
            description TEXT,
            reference_id INT DEFAULT NULL,
            reference_type VARCHAR(50) DEFAULT NULL,
            created_by VARCHAR(255) DEFAULT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_safe_tx_type (type),
            INDEX idx_safe_tx_created (created_at),
            INDEX idx_safe_tx_category (category_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """))
    
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS safe_budgets (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            period ENUM('monthly', 'quarterly', 'yearly') NOT NULL DEFAULT 'monthly',
            year INT NOT NULL,
            month INT DEFAULT NULL,
            quarter INT DEFAULT NULL,
            planned_income DECIMAL(14,2) NOT NULL DEFAULT 0.00,
            planned_expenses DECIMAL(14,2) NOT NULL DEFAULT 0.00,
            actual_income DECIMAL(14,2) NOT NULL DEFAULT 0.00,
            actual_expenses DECIMAL(14,2) NOT NULL DEFAULT 0.00,
            status ENUM('draft', 'active', 'closed') NOT NULL DEFAULT 'draft',
            note TEXT,
            created_by VARCHAR(255) DEFAULT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_budget_period (year, month),
            INDEX idx_budget_status (status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """))
    
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS safe_budget_items (
            id INT AUTO_INCREMENT PRIMARY KEY,
            budget_id INT NOT NULL,
            category_id INT DEFAULT NULL,
            category_name VARCHAR(255) DEFAULT NULL,
            type ENUM('income', 'expense') NOT NULL DEFAULT 'expense',
            planned_amount DECIMAL(14,2) NOT NULL DEFAULT 0.00,
            actual_amount DECIMAL(14,2) NOT NULL DEFAULT 0.00,
            limit_amount DECIMAL(14,2) DEFAULT NULL,
            alert_threshold DECIMAL(5,2) DEFAULT 80.00,
            note TEXT,
            FOREIGN KEY (budget_id) REFERENCES safe_budgets(id) ON DELETE CASCADE,
            INDEX idx_budget_item_budget (budget_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """))
    
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS safe_budget_alerts (
            id INT AUTO_INCREMENT PRIMARY KEY,
            budget_id INT NOT NULL,
            budget_item_id INT DEFAULT NULL,
            alert_type ENUM('threshold_reached', 'limit_exceeded', 'budget_overrun') NOT NULL,
            message TEXT NOT NULL,
            is_read BOOLEAN DEFAULT FALSE,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (budget_id) REFERENCES safe_budgets(id) ON DELETE CASCADE,
            INDEX idx_alert_unread (is_read, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """))
    
    # Ініціалізувати сейф
    existing = db.execute(text("SELECT id FROM admin_safe WHERE id = 1")).fetchone()
    if not existing:
        db.execute(text("INSERT INTO admin_safe (id, balance, note) VALUES (1, 0.00, 'Початковий баланс')"))
    
    db.commit()


def _get_safe_balance(db: Session) -> float:
    """Отримати поточний баланс сейфу"""
    row = db.execute(text("SELECT balance FROM admin_safe WHERE id = 1")).fetchone()
    return float(row[0]) if row else 0.0


def _update_safe_balance(db: Session, new_balance: float):
    """Оновити баланс сейфу"""
    db.execute(text("""
        UPDATE admin_safe SET balance = :balance, last_operation_at = NOW() WHERE id = 1
    """), {"balance": new_balance})


def _check_budget_alerts(db: Session, category_id: int, expense_amount: float):
    """Перевірити чи витрата не перевищує ліміт бюджету"""
    today = date.today()
    
    # Знайти активний бюджет
    budget = db.execute(text("""
        SELECT b.id, bi.id as item_id, bi.planned_amount, bi.actual_amount, 
               bi.limit_amount, bi.alert_threshold, bi.category_name
        FROM safe_budgets b
        JOIN safe_budget_items bi ON bi.budget_id = b.id
        WHERE b.status = 'active' 
        AND b.year = :year AND (b.month = :month OR b.month IS NULL)
        AND bi.category_id = :cat_id AND bi.type = 'expense'
        LIMIT 1
    """), {"year": today.year, "month": today.month, "cat_id": category_id}).fetchone()
    
    if not budget:
        return
    
    new_actual = float(budget[3] or 0) + expense_amount
    planned = float(budget[2] or 0)
    limit_amt = float(budget[4]) if budget[4] else None
    threshold = float(budget[5] or 80)
    cat_name = budget[6] or "Без категорії"
    
    # Оновити actual_amount
    db.execute(text("""
        UPDATE safe_budget_items SET actual_amount = :actual WHERE id = :id
    """), {"actual": new_actual, "id": budget[1]})
    
    # Оновити загальний actual_expenses бюджету
    db.execute(text("""
        UPDATE safe_budgets SET actual_expenses = (
            SELECT COALESCE(SUM(actual_amount), 0) FROM safe_budget_items 
            WHERE budget_id = :bid AND type = 'expense'
        ) WHERE id = :bid
    """), {"bid": budget[0]})
    
    # Перевірити ліміт
    check_amount = limit_amt if limit_amt else planned
    if check_amount > 0:
        percent_used = (new_actual / check_amount) * 100
        
        if percent_used >= 100:
            db.execute(text("""
                INSERT INTO safe_budget_alerts (budget_id, budget_item_id, alert_type, message)
                VALUES (:bid, :biid, 'limit_exceeded', :msg)
            """), {
                "bid": budget[0], "biid": budget[1],
                "msg": f"⚠️ Ліміт перевищено! {cat_name}: витрачено ₴{new_actual:.0f} з ₴{check_amount:.0f} ({percent_used:.0f}%)"
            })
        elif percent_used >= threshold:
            # Перевірити чи алерт вже був
            existing_alert = db.execute(text("""
                SELECT id FROM safe_budget_alerts 
                WHERE budget_item_id = :biid AND alert_type = 'threshold_reached'
                AND DATE(created_at) = CURDATE()
            """), {"biid": budget[1]}).fetchone()
            
            if not existing_alert:
                db.execute(text("""
                    INSERT INTO safe_budget_alerts (budget_id, budget_item_id, alert_type, message)
                    VALUES (:bid, :biid, 'threshold_reached', :msg)
                """), {
                    "bid": budget[0], "biid": budget[1],
                    "msg": f"⚡ Увага! {cat_name}: витрачено {percent_used:.0f}% бюджету (₴{new_actual:.0f} з ₴{check_amount:.0f})"
                })


# ============================================================
# ENDPOINTS: Dashboard
# ============================================================

@router.get("/dashboard")
async def get_safe_dashboard(
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Головний дашборд сейфу"""
    _ensure_safe_tables(db)
    
    today = date.today()
    balance = _get_safe_balance(db)
    
    # Статистика за поточний місяць
    month_stats = db.execute(text("""
        SELECT 
            COALESCE(SUM(CASE WHEN type = 'deposit' THEN amount ELSE 0 END), 0) as deposits,
            COALESCE(SUM(CASE WHEN type IN ('withdrawal', 'expense') THEN amount ELSE 0 END), 0) as expenses,
            COUNT(*) as operations
        FROM safe_transactions
        WHERE MONTH(created_at) = :month AND YEAR(created_at) = :year
    """), {"month": today.month, "year": today.year}).fetchone()
    
    # Останні 5 операцій
    recent = db.execute(text("""
        SELECT id, type, amount, balance_after, source, description, created_by, created_at
        FROM safe_transactions
        ORDER BY created_at DESC
        LIMIT 5
    """)).fetchall()
    
    recent_items = []
    for r in recent:
        recent_items.append({
            "id": r[0], "type": r[1], "amount": float(r[2]),
            "balance_after": float(r[3]), "source": r[4],
            "description": r[5], "created_by": r[6],
            "created_at": r[7].isoformat() if r[7] else None
        })
    
    # Непрочитані алерти
    alerts_count = db.execute(text("""
        SELECT COUNT(*) FROM safe_budget_alerts WHERE is_read = FALSE
    """)).scalar() or 0
    
    # Активний бюджет
    active_budget = db.execute(text("""
        SELECT id, name, planned_income, planned_expenses, actual_income, actual_expenses
        FROM safe_budgets
        WHERE status = 'active' AND year = :year AND (month = :month OR month IS NULL)
        ORDER BY month DESC LIMIT 1
    """), {"year": today.year, "month": today.month}).fetchone()
    
    budget_info = None
    if active_budget:
        budget_info = {
            "id": active_budget[0],
            "name": active_budget[1],
            "planned_income": float(active_budget[2]),
            "planned_expenses": float(active_budget[3]),
            "actual_income": float(active_budget[4]),
            "actual_expenses": float(active_budget[5]),
            "expenses_percent": round((float(active_budget[5]) / float(active_budget[3]) * 100), 1) if float(active_budget[3]) > 0 else 0
        }
    
    return {
        "balance": balance,
        "month_deposits": float(month_stats[0]) if month_stats else 0,
        "month_expenses": float(month_stats[1]) if month_stats else 0,
        "month_operations": int(month_stats[2]) if month_stats else 0,
        "recent_transactions": recent_items,
        "unread_alerts": alerts_count,
        "active_budget": budget_info
    }


# ============================================================
# ENDPOINTS: Операції сейфу
# ============================================================

@router.post("/deposit")
async def safe_deposit(
    data: SafeDepositCreate,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Поповнення сейфу (інкасація з каси або ручне)"""
    _ensure_safe_tables(db)
    
    if data.amount <= 0:
        raise HTTPException(status_code=400, detail="Сума має бути більше 0")
    
    balance = _get_safe_balance(db)
    new_balance = balance + data.amount
    
    _update_safe_balance(db, new_balance)
    
    db.execute(text("""
        INSERT INTO safe_transactions (type, amount, balance_after, source, description, created_by)
        VALUES ('deposit', :amount, :balance, :source, :desc, :by)
    """), {
        "amount": data.amount,
        "balance": new_balance,
        "source": data.source,
        "desc": data.description or f"Поповнення сейфу ({data.source})",
        "by": user["name"]
    })
    
    db.commit()
    
    return {
        "success": True,
        "balance": new_balance,
        "message": f"Сейф поповнено на ₴{data.amount:.2f}"
    }


@router.post("/expense")
async def safe_expense(
    data: SafeExpenseCreate,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Витрата з сейфу"""
    _ensure_safe_tables(db)
    
    if data.amount <= 0:
        raise HTTPException(status_code=400, detail="Сума має бути більше 0")
    
    balance = _get_safe_balance(db)
    
    if data.amount > balance:
        raise HTTPException(status_code=400, detail=f"Недостатньо коштів у сейфі. Баланс: ₴{balance:.2f}")
    
    new_balance = balance - data.amount
    _update_safe_balance(db, new_balance)
    
    db.execute(text("""
        INSERT INTO safe_transactions (type, amount, balance_after, source, category_id, description, created_by)
        VALUES ('expense', :amount, :balance, :source, :cat_id, :desc, :by)
    """), {
        "amount": data.amount,
        "balance": new_balance,
        "source": data.source,
        "cat_id": data.category_id,
        "desc": data.description,
        "by": user["name"]
    })
    
    # Перевірити бюджетні ліміти
    if data.category_id:
        _check_budget_alerts(db, data.category_id, data.amount)
    
    db.commit()
    
    return {
        "success": True,
        "balance": new_balance,
        "message": f"Витрата ₴{data.amount:.2f}: {data.description}"
    }


@router.post("/adjustment")
async def safe_adjustment(
    data: SafeAdjustmentCreate,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Коригування балансу (ручне)"""
    _ensure_safe_tables(db)
    
    balance = _get_safe_balance(db)
    new_balance = balance + data.amount
    
    if new_balance < 0:
        raise HTTPException(status_code=400, detail="Баланс не може бути від'ємним")
    
    _update_safe_balance(db, new_balance)
    
    db.execute(text("""
        INSERT INTO safe_transactions (type, amount, balance_after, source, description, created_by)
        VALUES ('adjustment', :amount, :balance, 'manual', :desc, :by)
    """), {
        "amount": data.amount,
        "balance": new_balance,
        "desc": data.description,
        "by": user["name"]
    })
    
    db.commit()
    
    sign = "+" if data.amount > 0 else ""
    return {
        "success": True,
        "balance": new_balance,
        "message": f"Коригування {sign}₴{data.amount:.2f}: {data.description}"
    }


# ============================================================
# ENDPOINTS: Історія операцій
# ============================================================

@router.get("/transactions")
async def list_safe_transactions(
    page: int = 1,
    limit: int = 20,
    type: Optional[str] = None,
    period: str = "month",
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Список операцій сейфу"""
    _ensure_safe_tables(db)
    
    conditions = ["1=1"]
    params = {}
    
    if type:
        conditions.append("t.type = :type")
        params["type"] = type
    
    if period == "day":
        conditions.append("DATE(t.created_at) = CURDATE()")
    elif period == "week":
        conditions.append("t.created_at >= DATE_SUB(CURDATE(), INTERVAL 7 DAY)")
    elif period == "month":
        conditions.append("MONTH(t.created_at) = MONTH(CURDATE()) AND YEAR(t.created_at) = YEAR(CURDATE())")
    elif period == "year":
        conditions.append("YEAR(t.created_at) = YEAR(CURDATE())")
    
    where = " AND ".join(conditions)
    
    # Count
    total = db.execute(text(f"SELECT COUNT(*) FROM safe_transactions t WHERE {where}"), params).scalar() or 0
    
    # Items
    offset = (page - 1) * limit
    params["limit"] = limit
    params["offset"] = offset
    
    rows = db.execute(text(f"""
        SELECT t.id, t.type, t.amount, t.balance_after, t.source, t.category_id,
               t.description, t.reference_id, t.reference_type, t.created_by, t.created_at,
               c.name as category_name
        FROM safe_transactions t
        LEFT JOIN fin_categories c ON c.id = t.category_id
        WHERE {where}
        ORDER BY t.created_at DESC
        LIMIT :limit OFFSET :offset
    """), params).fetchall()
    
    items = []
    for r in rows:
        items.append({
            "id": r[0], "type": r[1], "amount": float(r[2]),
            "balance_after": float(r[3]), "source": r[4],
            "category_id": r[5], "description": r[6],
            "reference_id": r[7], "reference_type": r[8],
            "created_by": r[9],
            "created_at": r[10].isoformat() if r[10] else None,
            "category_name": r[11]
        })
    
    # Підсумки
    summary = db.execute(text(f"""
        SELECT 
            COALESCE(SUM(CASE WHEN t.type = 'deposit' THEN t.amount ELSE 0 END), 0) as total_in,
            COALESCE(SUM(CASE WHEN t.type IN ('withdrawal', 'expense') THEN t.amount ELSE 0 END), 0) as total_out
        FROM safe_transactions t
        WHERE {where}
    """), {k: v for k, v in params.items() if k not in ('limit', 'offset')}).fetchone()
    
    return {
        "items": items,
        "total": total,
        "page": page,
        "pages": (total + limit - 1) // limit,
        "summary": {
            "total_in": float(summary[0]) if summary else 0,
            "total_out": float(summary[1]) if summary else 0
        }
    }


# ============================================================
# ENDPOINTS: Бюджети
# ============================================================

@router.get("/budgets")
async def list_budgets(
    year: Optional[int] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Список бюджетів"""
    _ensure_safe_tables(db)
    
    conditions = ["1=1"]
    params = {}
    
    if year:
        conditions.append("b.year = :year")
        params["year"] = year
    if status:
        conditions.append("b.status = :status")
        params["status"] = status
    
    where = " AND ".join(conditions)
    
    rows = db.execute(text(f"""
        SELECT b.id, b.name, b.period, b.year, b.month, b.quarter,
               b.planned_income, b.planned_expenses, b.actual_income, b.actual_expenses,
               b.status, b.note, b.created_by, b.created_at
        FROM safe_budgets b
        WHERE {where}
        ORDER BY b.year DESC, b.month DESC, b.created_at DESC
    """), params).fetchall()
    
    budgets = []
    for r in rows:
        planned_exp = float(r[7] or 0)
        actual_exp = float(r[9] or 0)
        budgets.append({
            "id": r[0], "name": r[1], "period": r[2],
            "year": r[3], "month": r[4], "quarter": r[5],
            "planned_income": float(r[6] or 0),
            "planned_expenses": planned_exp,
            "actual_income": float(r[8] or 0),
            "actual_expenses": actual_exp,
            "expenses_percent": round((actual_exp / planned_exp * 100), 1) if planned_exp > 0 else 0,
            "status": r[10], "note": r[11],
            "created_by": r[12],
            "created_at": r[13].isoformat() if r[13] else None
        })
    
    return {"budgets": budgets}


@router.post("/budgets")
async def create_budget(
    data: BudgetCreate,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Створити бюджет"""
    _ensure_safe_tables(db)
    
    db.execute(text("""
        INSERT INTO safe_budgets (name, period, year, month, quarter, planned_income, planned_expenses, note, created_by, status)
        VALUES (:name, :period, :year, :month, :quarter, :pi, :pe, :note, :by, 'draft')
    """), {
        "name": data.name, "period": data.period,
        "year": data.year, "month": data.month, "quarter": data.quarter,
        "pi": data.planned_income, "pe": data.planned_expenses,
        "note": data.note, "by": user["name"]
    })
    
    budget_id = db.execute(text("SELECT LAST_INSERT_ID()")).scalar()
    db.commit()
    
    return {"success": True, "budget_id": budget_id, "message": "Бюджет створено"}


@router.get("/budgets/{budget_id}")
async def get_budget_detail(
    budget_id: int,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Деталі бюджету з статтями"""
    _ensure_safe_tables(db)
    
    budget = db.execute(text("""
        SELECT id, name, period, year, month, quarter, planned_income, planned_expenses,
               actual_income, actual_expenses, status, note, created_by, created_at
        FROM safe_budgets WHERE id = :id
    """), {"id": budget_id}).fetchone()
    
    if not budget:
        raise HTTPException(status_code=404, detail="Бюджет не знайдено")
    
    items = db.execute(text("""
        SELECT id, category_id, category_name, type, planned_amount, actual_amount,
               limit_amount, alert_threshold, note
        FROM safe_budget_items WHERE budget_id = :bid
        ORDER BY type, planned_amount DESC
    """), {"bid": budget_id}).fetchall()
    
    budget_items = []
    for i in items:
        planned = float(i[4] or 0)
        actual = float(i[5] or 0)
        limit_amt = float(i[6]) if i[6] else None
        budget_items.append({
            "id": i[0], "category_id": i[1], "category_name": i[2],
            "type": i[3], "planned_amount": planned,
            "actual_amount": actual,
            "limit_amount": limit_amt,
            "alert_threshold": float(i[7] or 80),
            "percent_used": round((actual / planned * 100), 1) if planned > 0 else 0,
            "is_over_limit": actual > (limit_amt or planned) if (limit_amt or planned) > 0 else False,
            "note": i[8]
        })
    
    planned_exp = float(budget[7] or 0)
    actual_exp = float(budget[9] or 0)
    
    return {
        "id": budget[0], "name": budget[1], "period": budget[2],
        "year": budget[3], "month": budget[4], "quarter": budget[5],
        "planned_income": float(budget[6] or 0),
        "planned_expenses": planned_exp,
        "actual_income": float(budget[8] or 0),
        "actual_expenses": actual_exp,
        "expenses_percent": round((actual_exp / planned_exp * 100), 1) if planned_exp > 0 else 0,
        "status": budget[10], "note": budget[11],
        "created_by": budget[12],
        "created_at": budget[13].isoformat() if budget[13] else None,
        "items": budget_items
    }


@router.put("/budgets/{budget_id}")
async def update_budget(
    budget_id: int,
    data: BudgetCreate,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Оновити бюджет"""
    _ensure_safe_tables(db)
    
    db.execute(text("""
        UPDATE safe_budgets 
        SET name = :name, planned_income = :pi, planned_expenses = :pe, note = :note
        WHERE id = :id
    """), {
        "name": data.name, "pi": data.planned_income,
        "pe": data.planned_expenses, "note": data.note, "id": budget_id
    })
    db.commit()
    
    return {"success": True, "message": "Бюджет оновлено"}


@router.post("/budgets/{budget_id}/activate")
async def activate_budget(
    budget_id: int,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Активувати бюджет"""
    _ensure_safe_tables(db)
    
    db.execute(text("UPDATE safe_budgets SET status = 'active' WHERE id = :id"), {"id": budget_id})
    db.commit()
    
    return {"success": True, "message": "Бюджет активовано"}


@router.post("/budgets/{budget_id}/close")
async def close_budget(
    budget_id: int,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Закрити бюджет"""
    _ensure_safe_tables(db)
    
    db.execute(text("UPDATE safe_budgets SET status = 'closed' WHERE id = :id"), {"id": budget_id})
    db.commit()
    
    return {"success": True, "message": "Бюджет закрито"}


@router.delete("/budgets/{budget_id}")
async def delete_budget(
    budget_id: int,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Видалити бюджет"""
    _ensure_safe_tables(db)
    
    db.execute(text("DELETE FROM safe_budget_items WHERE budget_id = :id"), {"id": budget_id})
    db.execute(text("DELETE FROM safe_budget_alerts WHERE budget_id = :id"), {"id": budget_id})
    db.execute(text("DELETE FROM safe_budgets WHERE id = :id"), {"id": budget_id})
    db.commit()
    
    return {"success": True, "message": "Бюджет видалено"}


# ============================================================
# ENDPOINTS: Статті бюджету
# ============================================================

@router.post("/budgets/{budget_id}/items")
async def add_budget_item(
    budget_id: int,
    data: BudgetItemCreate,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Додати статтю до бюджету"""
    _ensure_safe_tables(db)
    
    # Якщо category_name не задано, спробувати отримати з fin_categories
    cat_name = data.category_name
    if not cat_name and data.category_id:
        cat_row = db.execute(text("SELECT name FROM fin_categories WHERE id = :id"), {"id": data.category_id}).fetchone()
        cat_name = cat_row[0] if cat_row else None
    
    db.execute(text("""
        INSERT INTO safe_budget_items (budget_id, category_id, category_name, type, planned_amount, limit_amount, alert_threshold, note)
        VALUES (:bid, :cid, :cname, :type, :planned, :limit, :threshold, :note)
    """), {
        "bid": budget_id, "cid": data.category_id, "cname": cat_name,
        "type": data.type, "planned": data.planned_amount,
        "limit": data.limit_amount, "threshold": data.alert_threshold,
        "note": data.note
    })
    
    # Перерахувати planned_expenses бюджету
    if data.type == "expense":
        db.execute(text("""
            UPDATE safe_budgets SET planned_expenses = (
                SELECT COALESCE(SUM(planned_amount), 0) FROM safe_budget_items WHERE budget_id = :bid AND type = 'expense'
            ) WHERE id = :bid
        """), {"bid": budget_id})
    else:
        db.execute(text("""
            UPDATE safe_budgets SET planned_income = (
                SELECT COALESCE(SUM(planned_amount), 0) FROM safe_budget_items WHERE budget_id = :bid AND type = 'income'
            ) WHERE id = :bid
        """), {"bid": budget_id})
    
    db.commit()
    
    return {"success": True, "message": "Статтю додано"}


@router.delete("/budgets/{budget_id}/items/{item_id}")
async def delete_budget_item(
    budget_id: int,
    item_id: int,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Видалити статтю бюджету"""
    _ensure_safe_tables(db)
    
    db.execute(text("DELETE FROM safe_budget_items WHERE id = :id AND budget_id = :bid"), {"id": item_id, "bid": budget_id})
    
    # Перерахувати
    db.execute(text("""
        UPDATE safe_budgets SET 
            planned_expenses = (SELECT COALESCE(SUM(planned_amount), 0) FROM safe_budget_items WHERE budget_id = :bid AND type = 'expense'),
            planned_income = (SELECT COALESCE(SUM(planned_amount), 0) FROM safe_budget_items WHERE budget_id = :bid AND type = 'income')
        WHERE id = :bid
    """), {"bid": budget_id})
    
    db.commit()
    
    return {"success": True, "message": "Статтю видалено"}


# ============================================================
# ENDPOINTS: Алерти
# ============================================================

@router.get("/alerts")
async def list_alerts(
    unread_only: bool = True,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Список алертів бюджету"""
    _ensure_safe_tables(db)
    
    condition = "WHERE a.is_read = FALSE" if unread_only else ""
    
    rows = db.execute(text(f"""
        SELECT a.id, a.budget_id, a.budget_item_id, a.alert_type, a.message, a.is_read, a.created_at,
               b.name as budget_name
        FROM safe_budget_alerts a
        JOIN safe_budgets b ON b.id = a.budget_id
        {condition}
        ORDER BY a.created_at DESC
        LIMIT 50
    """)).fetchall()
    
    alerts = []
    for r in rows:
        alerts.append({
            "id": r[0], "budget_id": r[1], "budget_item_id": r[2],
            "alert_type": r[3], "message": r[4], "is_read": bool(r[5]),
            "created_at": r[6].isoformat() if r[6] else None,
            "budget_name": r[7]
        })
    
    return {"alerts": alerts}


@router.post("/alerts/mark-read")
async def mark_alerts_read(
    alert_ids: List[int] = None,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """Позначити алерти як прочитані"""
    _ensure_safe_tables(db)
    
    if alert_ids:
        placeholders = ",".join([str(int(i)) for i in alert_ids])
        db.execute(text(f"UPDATE safe_budget_alerts SET is_read = TRUE WHERE id IN ({placeholders})"))
    else:
        db.execute(text("UPDATE safe_budget_alerts SET is_read = TRUE WHERE is_read = FALSE"))
    
    db.commit()
    
    return {"success": True, "message": "Алерти позначено як прочитані"}


# ============================================================
# INTEGRATION: Автоматичне поповнення при інкасації
# ============================================================

@router.post("/from-collection")
async def deposit_from_collection(
    amount: float,
    collection_id: Optional[int] = None,
    note: Optional[str] = None,
    db: Session = Depends(get_rh_db),
    user: dict = Depends(require_admin)
):
    """
    Поповнити сейф з інкасації.
    Викликається після успішної інкасації з каси.
    """
    _ensure_safe_tables(db)
    
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Сума має бути більше 0")
    
    balance = _get_safe_balance(db)
    new_balance = balance + amount
    
    _update_safe_balance(db, new_balance)
    
    db.execute(text("""
        INSERT INTO safe_transactions (type, amount, balance_after, source, description, reference_id, reference_type, created_by)
        VALUES ('deposit', :amount, :balance, 'collection', :desc, :ref_id, 'collection', :by)
    """), {
        "amount": amount,
        "balance": new_balance,
        "desc": note or f"Інкасація з каси ₴{amount:.2f}",
        "ref_id": collection_id,
        "by": user["name"]
    })
    
    # Оновити actual_income в активному бюджеті
    today = date.today()
    active_budget = db.execute(text("""
        SELECT id FROM safe_budgets
        WHERE status = 'active' AND year = :year AND (month = :month OR month IS NULL)
        LIMIT 1
    """), {"year": today.year, "month": today.month}).fetchone()
    
    if active_budget:
        db.execute(text("""
            UPDATE safe_budgets SET actual_income = actual_income + :amount WHERE id = :id
        """), {"amount": amount, "id": active_budget[0]})
    
    db.commit()
    
    return {
        "success": True,
        "balance": new_balance,
        "message": f"Сейф поповнено з інкасації: ₴{amount:.2f}"
    }