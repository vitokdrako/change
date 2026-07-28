# Architecture Design

## System Overview
FarForRent RentalHub — платформа управління орендою декору та реквізиту. Складається з FastAPI бекенду (Python) та React фронтенду, підключених до MySQL бази даних (farforre_rentalhub).

## Tech Stack
- **Backend**: FastAPI (Python 3.x), SQLAlchemy, PyMySQL
- **Frontend**: React (JSX/TSX), Axios
- **Database**: MySQL 8.x (farforre.mysql.tools)
- **Auth**: JWT (HS256), bcrypt для паролів
- **Hosting**: VPS (173.242.49.48), домени farforrent.com.ua

## Module Design
| Module | Responsibility | Key Files |
|--------|---------------|-----------|
| Orders | CRUD замовлень, lifecycle, статуси | routes/orders.py |
| Finance | Платежі, транзакції, депозити, витрати | routes/finance.py, routes/admin_finance.py |
| Issue Cards | Видача товарів клієнту | routes/issue_cards.py |
| Return Cards | Повернення товарів | routes/return_cards.py |
| Partial Returns | Часткові повернення, продовження | routes/partial_returns.py |
| Damage Cases | Пошкодження, заморозка товарів | routes/damage_cases.py |
| Products | Каталог, інвентар, зображення | routes/products.py, routes/inventory.py |
| Auth | Авторизація, JWT токени | routes/auth.py |
| Admin | Адмін-панель, управління | routes/admin.py, routes/admin_orders.py |
| Expense Management | Управління витратами | routes/expense_management.py |
| Documents | Договори, акти, підписи | routes/documents.py, routes/document_*.py |

## Tech Decisions
| Decision | Choice | Rationale |
|----------|--------|-----------|
| Фінансова синхронізація | Односторонній тригер fp→tx | Міграція 006: запобігає дублікатам |
| Подвійний запис | fin_payments + fin_transactions | fp як джерело правди, tx створюється тригером або кодом |
| View для читання | v_order_finance | Агрегує всі фінансові дані замовлення |
| Auth fallback | RentalHub users → OpenCart oc_user | Поступова міграція з OpenCart |
| DB Connection | SQLAlchemy + PyMySQL direct | SQLAlchemy для ORM, PyMySQL для складних транзакцій |

## File Tree Plan
```
backend/
├── server.py              # FastAPI app, CORS, routers
├── database_rentalhub.py  # DB connection (SQLAlchemy)
├── routes/
│   ├── orders.py          # Order CRUD + lifecycle
│   ├── finance.py         # Payments, deposits, expenses
│   ├── admin_finance.py   # Admin finance (v_order_finance)
│   ├── issue_cards.py     # Issue cards management
│   ├── return_cards.py    # Return cards
│   ├── partial_returns.py # Partial returns + extensions
│   ├── damage_cases.py    # Damage processing
│   ├── auth.py            # Authentication
│   └── ...                # 60+ route files
├── migrations/
│   ├── 005_fix_fin_triggers_recursion.sql
│   ├── 006_drop_fin_transactions_after_insert.sql
│   └── ...
├── tests/
│   └── test_order_lifecycle_agent.py  # Full lifecycle test
└── utils/
    └── user_tracking_helper.py
frontend/
├── src/
│   ├── pages/
│   │   ├── NewOrderCleanWorkspace.jsx
│   │   ├── ReturnOrderWorkspace.jsx
│   │   └── ...
│   ├── components/
│   │   ├── order-workspace/
│   │   ├── finance/
│   │   └── admin/
│   └── api/client.ts
```

## Implementation Guide
### Order Lifecycle
1. **Created** → `POST /api/orders` (status: awaiting_customer)
2. **Accepted** → `POST /api/orders/{id}/accept` (status: processing, creates issue_card + fin_transactions accruals)
3. **Issued** → `POST /api/issue-cards/{id}/complete` (status: issued)
4. **Returned** → `POST /api/decor-orders/{id}/complete-return` (status: returned)
5. **Archived** → `POST /api/decor-orders/{id}/archive`

### Financial Flow
- **Pattern A** (main payment): code creates fin_transactions → gets tx_id → creates fin_payments with tx_id → trigger SKIPS
- **Pattern B** (admin/partial): code creates fin_payments WITHOUT tx_id → trigger creates fin_transactions automatically
- **NEVER** both patterns for same payment (prevents duplicates)