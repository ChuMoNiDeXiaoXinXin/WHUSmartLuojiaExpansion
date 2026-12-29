import json
from pathlib import Path
from flask import Blueprint, render_template, abort, request, session, jsonify, url_for, redirect

student_bp = Blueprint('student', __name__)


@student_bp.route('/Student')
def students_page():
    """我的页面（供角色切换与退出登录使用）"""
    if not session.get('id'):
        return redirect(url_for('login'))
    return render_template('Students/users.html',
                           canteen_roles=session.get('all_roles') or session.get('roles') or [])


@student_bp.route('/api/avatar')
def api_avatar():
    uid = request.args.get('id')          # 前端传学号
    if not uid:
        return jsonify({'avatar': None})

    # 读取users.json
    users_path = Path(__file__).resolve().parent.parent / 'data' / 'users.json'
    with open(users_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    for u in data:
        if u.get('id') == uid:            # 按学号严格匹配
            img = u.get('image')
            if not img:
                return jsonify({'avatar': None})
            img = img.replace('\\', '/')
            if '.' in img.split('/')[-1] and not img.startswith('data:'):
                img = url_for('static', filename='Images/' + img.split('/')[-1])
            return jsonify({'avatar': img})
            break

    return jsonify({'avatar': None})