from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from sqlalchemy import func

app = Flask(__name__)
app.secret_key = 'super-secret-key-2025'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///news.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ------------------ Модели ------------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(50), default='reader')

class Rubric(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)

class Article(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default='draft')
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    rubric_id = db.Column(db.Integer, db.ForeignKey('rubric.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    published_at = db.Column(db.DateTime)
    views = db.Column(db.Integer, default=0)
    rejection_reason = db.Column(db.Text)
    author = db.relationship('User', backref='articles')
    rubric = db.relationship('Rubric', backref='articles')

class Subscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    rubric_id = db.Column(db.Integer, db.ForeignKey('rubric.id'))
    rubric = db.relationship('Rubric')
    __table_args__ = (db.UniqueConstraint('user_id', 'rubric_id', name='unique_sub'),)

class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    article_id = db.Column(db.Integer, db.ForeignKey('article.id'))
    rubric_id = db.Column(db.Integer, db.ForeignKey('rubric.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ------------------ Контекстный процессор (для картинок и сайдбара) ------------------
@app.context_processor
def inject_globals():
    from flask import url_for
    def rubric_image(rubric_name, width=400, height=240):
        mapping = {
            'Культура': 'culture.jpg',
            'Спорт': 'sport.jpg',
            'Происшествия': 'incident.jpg',
            'Образование': 'education.jpg',
            'ЖКХ': 'housing.jpg',
            'Здоровье': 'health.jpg',
        }
        filename = mapping.get(rubric_name, 'default.jpg')
        return url_for('static', filename=f'images/{filename}')
    popular_articles = Article.query.filter_by(status='published').order_by(Article.views.desc()).limit(5).all()
    all_rubrics = Rubric.query.all()
    return dict(rubric_image=rubric_image, popular_articles=popular_articles, all_rubrics=all_rubrics)

# ------------------ Маршруты ------------------
@app.route('/')
def index():
    articles = Article.query.filter_by(status='published').order_by(Article.published_at.desc()).all()
    top_articles = Article.query.filter_by(status='published').order_by(Article.views.desc()).limit(3).all()
    return render_template('index.html', articles=articles, top_articles=top_articles)

@app.route('/article/<int:id>')
def article_detail(id):
    article = Article.query.get_or_404(id)
    if article.status != 'published' and not (current_user.is_authenticated and current_user.role in ['editor', 'admin']):
        flash('Статья не опубликована или удалена', 'danger')
        return redirect(url_for('index'))
    article.views += 1
    db.session.commit()
    related = Article.query.filter_by(rubric_id=article.rubric_id, status='published').filter(Article.id != article.id).limit(3).all()
    return render_template('article_detail.html', article=article, related=related)

@app.route('/rubric/<int:id>')
def rubric_articles(id):
    rubric = Rubric.query.get_or_404(id)
    articles = Article.query.filter_by(rubric_id=id, status='published').order_by(Article.published_at.desc()).all()
    return render_template('rubric.html', rubric=rubric, articles=articles)

@app.route('/search')
def search():
    query = request.args.get('q', '')
    if query:
        articles = Article.query.filter(Article.title.contains(query), Article.status=='published').all()
    else:
        articles = []
    return render_template('search.html', query=query, articles=articles)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = generate_password_hash(request.form['password'])
        if User.query.filter_by(username=username).first():
            flash('Логин занят', 'danger')
            return redirect(url_for('register'))
        user = User(username=username, password=password, role='reader')
        db.session.add(user)
        db.session.commit()
        flash('Регистрация успешна, войдите', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = User.query.filter_by(username=request.form['username']).first()
        if user and check_password_hash(user.password, request.form['password']):
            login_user(user)
            return redirect(url_for('index'))
        flash('Неверный логин/пароль', 'danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/create_article', methods=['GET', 'POST'])
@login_required
def create_article():
    if current_user.role not in ['journalist', 'editor', 'admin']:
        flash('Нет прав', 'danger')
        return redirect(url_for('index'))
    rubrics = Rubric.query.all()
    if request.method == 'POST':
        art = Article(
            title=request.form['title'],
            content=request.form['content'],
            rubric_id=request.form['rubric_id'],
            author_id=current_user.id,
            status='moderation'
        )
        db.session.add(art)
        db.session.commit()
        flash('Статья отправлена на модерацию', 'success')
        return redirect(url_for('index'))
    return render_template('create_article.html', rubrics=rubrics)

@app.route('/moderate')
@login_required
def moderate_list():
    if current_user.role not in ['editor', 'admin']:
        flash('Нет прав', 'danger')
        return redirect(url_for('index'))
    articles = Article.query.filter_by(status='moderation').all()
    return render_template('moderate.html', articles=articles)

@app.route('/moderate/<int:id>/<action>')
@login_required
def moderate_action(id, action):
    if current_user.role not in ['editor', 'admin']:
        flash('Нет прав', 'danger')
        return redirect(url_for('index'))
    art = Article.query.get_or_404(id)
    if action == 'approve':
        art.status = 'published'
        art.published_at = datetime.utcnow()
        subs = Subscription.query.filter_by(rubric_id=art.rubric_id).all()
        for sub in subs:
            notif = Notification(user_id=sub.user_id, article_id=art.id, rubric_id=art.rubric_id)
            db.session.add(notif)
        db.session.commit()
        flash('Статья опубликована, уведомления созданы', 'success')
    elif action == 'reject':
        art.status = 'rejected'
        art.rejection_reason = 'Отклонено редактором'
        db.session.commit()
        flash('Статья отклонена', 'warning')
    return redirect(url_for('moderate_list'))

@app.route('/subscriptions', methods=['GET', 'POST'])
@login_required
def subscriptions():
    rubrics = Rubric.query.all()
    if request.method == 'POST':
        rubric_id = request.form['rubric_id']
        exists = Subscription.query.filter_by(user_id=current_user.id, rubric_id=rubric_id).first()
        if not exists:
            sub = Subscription(user_id=current_user.id, rubric_id=rubric_id)
            db.session.add(sub)
            db.session.commit()
            flash('Подписка оформлена', 'success')
        else:
            flash('Уже подписаны', 'info')
        return redirect(url_for('subscriptions'))
    my_subs = Subscription.query.filter_by(user_id=current_user.id).all()
    return render_template('subscriptions.html', rubrics=rubrics, my_subs=my_subs)

@app.route('/reports')
@login_required
def reports():
    if current_user.role not in ['editor', 'admin']:
        flash('Нет прав', 'danger')
        return redirect(url_for('index'))
    authors = db.session.query(User.username, func.count(Article.id)).join(Article, User.id == Article.author_id).filter(Article.status=='published').group_by(User.username).all()
    rubrics_count = db.session.query(Rubric.name, func.count(Article.id)).join(Article, Rubric.id == Article.rubric_id).filter(Article.status=='published').group_by(Rubric.name).all()
    statuses = db.session.query(Article.status, func.count(Article.id)).group_by(Article.status).all()
    return render_template('reports.html', authors=authors, rubrics=rubrics_count, statuses=statuses)

# ------------------ Администрирование (заглушки) ------------------
@app.route('/admin/rubrics')
@login_required
def admin_rubrics():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'danger')
        return redirect(url_for('index'))
    return '''
    <h2>Управление рубриками</h2>
    <p>Функция в разработке. Здесь будет таблица рубрик и форма добавления.</p>
    <a href="/">Вернуться на главную</a>
    '''

@app.route('/admin/users')
@login_required
def admin_users():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'danger')
        return redirect(url_for('index'))
    return '''
    <h2>Управление пользователями</h2>
    <p>Функция в разработке. Здесь будет список пользователей и смена ролей.</p>
    <a href="/">Вернуться на главную</a>
    '''

# ------------------ Создание демо-данных ------------------
def create_demo_data():
    if not Rubric.query.first():
        rubrics_names = ['Культура', 'Спорт', 'Происшествия', 'Образование', 'ЖКХ', 'Здоровье']
        for name in rubrics_names:
            db.session.add(Rubric(name=name))
        db.session.commit()
    if not User.query.first():
        users = [
            ('admin', 'admin', 'admin'),
            ('editor', 'editor', 'editor'),
            ('journalist', 'journalist', 'journalist'),
            ('reader', 'reader', 'reader'),
            ('alex', 'alex123', 'journalist'),
            ('maria', 'maria123', 'reader')
        ]
        for username, pwd, role in users:
            user = User(username=username, password=generate_password_hash(pwd), role=role)
            db.session.add(user)
        db.session.commit()
    if not Article.query.first():
        sample = [
            ('В парке открыли новую аллею', 'Полный текст: В центральном парке состоялось открытие аллеи в честь 75-летия города. Пришли сотни жителей.', 'Культура', 'alex', 'published'),
            ('Спартак выиграл чемпионат', 'Футбольный клуб "Спартак" выиграл золото, обыграв соперника со счетом 3:1.', 'Спорт', 'alex', 'published'),
            ('Отключение воды', 'Завтра с 9 до 18 часов будет отключена вода в нескольких районах из-за ремонта.', 'ЖКХ', 'journalist', 'published'),
            ('Новая школа', 'Школа на 1200 мест откроет двери 1 сентября. Уже закуплено оборудование.', 'Образование', 'alex', 'published'),
            ('Вакцинация от гриппа', 'Врачи рекомендуют привиться до начала эпидсезона.', 'Здоровье', 'journalist', 'moderation'),
            ('ДТП на трассе', 'Столкновение двух авто. Пострадавших нет.', 'Происшествия', 'journalist', 'draft')
        ]
        for title, content, rubric_name, author_name, status in sample:
            rubric = Rubric.query.filter_by(name=rubric_name).first()
            author = User.query.filter_by(username=author_name).first()
            if rubric and author:
                art = Article(
                    title=title,
                    content=content,
                    status=status,
                    author_id=author.id,
                    rubric_id=rubric.id,
                    published_at=datetime.utcnow() if status == 'published' else None
                )
                db.session.add(art)
        db.session.commit()
    # Подписки
    reader = User.query.filter_by(username='reader').first()
    if reader:
        for rubric_name in ['Культура', 'Спорт']:
            rubric = Rubric.query.filter_by(name=rubric_name).first()
            if not Subscription.query.filter_by(user_id=reader.id, rubric_id=rubric.id).first():
                db.session.add(Subscription(user_id=reader.id, rubric_id=rubric.id))
    admin = User.query.filter_by(username='admin').first()
    if admin:
        rubric = Rubric.query.filter_by(name='ЖКХ').first()
        if not Subscription.query.filter_by(user_id=admin.id, rubric_id=rubric.id).first():
            db.session.add(Subscription(user_id=admin.id, rubric_id=rubric.id))
    db.session.commit()

with app.app_context():
    db.create_all()
    create_demo_data()

if __name__ == '__main__':
    app.run(debug=True)