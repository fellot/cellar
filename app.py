import os
import re
from datetime import datetime

import pandas as pd
from flask import (Flask, flash, jsonify, redirect, render_template, request,
                   url_for)
from flask_sqlalchemy import SQLAlchemy


def create_app():
    """
    Factory to create and configure the Flask application. Using a factory
    pattern allows the application to be recreated in different contexts
    (testing versus production) without polluting the global namespace.
    """
    app = Flask(__name__)
    # Use a file‑based SQLite database. In production this can be swapped for
    # PostgreSQL by updating the URI below and installing psycopg2.
    db_path = os.path.join(os.path.dirname(__file__), 'cellar.db')
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_path}'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    # Secret key used to sign the session cookie. In production this should be
    # configured through an environment variable or secrets manager.
    app.secret_key = os.environ.get('SECRET_KEY', 'change‑me')

    db.init_app(app)

    with app.app_context():
        db.create_all()
        # When the database is empty, import the contents of the provided
        # spreadsheet. This allows the user to get started with their existing
        # inventory immediately. The import will only run once per new DB.
        if not Wine.query.first():
            load_initial_data(db)

    @app.context_processor
    def inject_now():
        """Inject the current UTC time into templates as `now()`"""
        return {'now': datetime.utcnow}

    # Register routes inside the factory to ensure they have access to the
    # application context when executed.
    register_routes(app)
    return app


def load_initial_data(db):
    """
    Populate the database with rows from the supplied Excel spreadsheet.
    Columns are mapped to model fields; missing columns will be ignored.
    """
    file_path = os.path.join(os.path.dirname(__file__), '..', 'cell_latest.xlsx')
    if not os.path.exists(file_path):
        return
    try:
        df = pd.read_excel(file_path)
    except Exception as exc:
        # If the file cannot be read, log the error and continue. The database
        # simply starts empty in this scenario.
        print(f"Failed to import initial data: {exc}")
        return
    # Normalise column names to lower case with underscores for easy mapping
    df.columns = [c.strip().lower().replace(' ', '_').replace('(', '').replace(')', '') for c in df.columns]
    for _, row in df.iterrows():
        wine = Wine(
            full_name=str(row.get('bottle', '')).strip() or None,
            country_region=str(row.get('country_&_region/appellation', '')).strip() or None,
            vintage=int(row.get('vintage')) if not pd.isna(row.get('vintage')) else None,
            drinking_window=str(row.get('drinking_window_approx.', '')).strip() or None,
            peak_year=str(row.get('peak_year', '')).strip() or None,
            food_pairing_notes=str(row.get('food_pairing_notes', '')).strip() or None,
            meal=str(row.get('meal_to_have_with_this_wine', '')).strip() or None,
            style=None,
            grapes=None,
            consumed=False
        )
        # Avoid inserting duplicate wines; duplicates determined by full_name and vintage
        if not Wine.query.filter_by(full_name=wine.full_name, vintage=wine.vintage).first():
            db.session.add(wine)
    db.session.commit()


def extract_wine_details(file_path):
    """
    Attempt to derive wine attributes from an image filename. Since OCR is not
    available in this environment, we rely on heuristics applied to the
    filename: detecting a year, country names and separating words into a
    plausible bottle name. This function returns a dictionary of fields,
    potentially containing None values when extraction fails.

    Parameters
    ----------
    file_path : str
        Absolute path to the uploaded image file.

    Returns
    -------
    dict
        A mapping of field names to extracted values.
    """
    # Use the base filename for heuristics; images uploaded by the user may
    # include details such as the wine name and year.
    filename = os.path.basename(file_path)
    name_without_ext = os.path.splitext(filename)[0]
    parts = re.split('[\s_\-]+', name_without_ext)
    full_name_tokens = []
    vintage_year = None
    # List of recognised countries to search for in the filename. The list is
    # deliberately limited to improve performance and avoid false positives.
    countries = [
        'France', 'Italy', 'Spain', 'USA', 'UnitedStates', 'Argentina', 'Chile',
        'Australia', 'NewZealand', 'Germany', 'Austria', 'Portugal', 'SouthAfrica',
        'Canada', 'Hungary', 'Greece', 'Turkey', 'Brazil', 'Uruguay'
    ]
    detected_country = None
    for p in parts:
        # Identify a four‑digit number as a candidate vintage year
        if re.fullmatch(r'\d{4}', p):
            year_int = int(p)
            if 1900 <= year_int <= datetime.now().year:
                vintage_year = year_int
                continue
        # Check for country names (case‑insensitive)
        for country in countries:
            if p.lower() == country.lower() and detected_country is None:
                detected_country = country
                break
        full_name_tokens.append(p)
    full_name = ' '.join(full_name_tokens).strip() if full_name_tokens else None
    return {
        'full_name': full_name if full_name else None,
        'country_region': detected_country,
        'vintage': vintage_year,
        # Without OCR we cannot deduce the remaining fields
        'drinking_window': None,
        'peak_year': None,
        'food_pairing_notes': None,
        'meal': None,
        'style': None,
        'grapes': None
    }


def register_routes(app):
    """
    Define all HTTP endpoints for the Flask application. Keeping route
    definitions in a helper function reduces the size of the factory and
    encourages modularity.
    """

    @app.route('/')
    def index():
        """
        Display the inventory list of wines. Supports search, consumption
        filtering and sorting via query parameters. All parameters are
        optional; unspecified ones default to showing all wines unsorted.
        """
        search_query = request.args.get('search', '', type=str).strip().lower()
        filter_consumed = request.args.get('filter', 'all', type=str)
        sort_field = request.args.get('sort', None, type=str)
        sort_order = request.args.get('order', 'asc', type=str)

        wines_query = Wine.query
        if filter_consumed == 'consumed':
            wines_query = wines_query.filter_by(consumed=True)
        elif filter_consumed == 'not_consumed':
            wines_query = wines_query.filter_by(consumed=False)

        if search_query:
            # Perform a case‑insensitive substring search across multiple fields
            search_term = f"%{search_query}%"
            wines_query = wines_query.filter(
                db.or_(
                    Wine.full_name.ilike(search_term),
                    Wine.country_region.ilike(search_term),
                    Wine.food_pairing_notes.ilike(search_term),
                    Wine.meal.ilike(search_term),
                    Wine.style.ilike(search_term),
                    Wine.grapes.ilike(search_term),
                    # Convert numeric vintage to string for searching
                    db.cast(Wine.vintage, db.String).ilike(search_term)
                )
            )

        # Sorting: map user‑friendly field names to model attributes
        sort_map = {
            'name': Wine.full_name,
            'vintage': Wine.vintage
        }
        if sort_field in sort_map:
            column = sort_map[sort_field]
            if sort_order == 'desc':
                wines_query = wines_query.order_by(column.desc())
            else:
                wines_query = wines_query.order_by(column.asc())
        else:
            # Default ordering by primary key for stability
            wines_query = wines_query.order_by(Wine.id.asc())

        wines = wines_query.all()
        return render_template('index.html', wines=wines, search_query=search_query,
                               filter_consumed=filter_consumed, sort_field=sort_field,
                               sort_order=sort_order)

    @app.route('/add', methods=['GET', 'POST'])
    def add_wine():
        """
        Render the wine addition form on GET. On POST, validate and insert a
        new wine into the database. An uploaded image can optionally be used
        to prefill fields via the extract route on the client side. Duplicate
        detection and validation errors are surfaced back to the user via
        flash messages.
        """
        if request.method == 'POST':
            full_name = request.form.get('full_name', '').strip() or None
            country_region = request.form.get('country_region', '').strip() or None
            vintage = request.form.get('vintage', '').strip() or None
            drinking_window = request.form.get('drinking_window', '').strip() or None
            peak_year = request.form.get('peak_year', '').strip() or None
            food_pairing_notes = request.form.get('food_pairing_notes', '').strip() or None
            meal = request.form.get('meal', '').strip() or None
            style = request.form.get('style', '').strip() or None
            grapes = request.form.get('grapes', '').strip() or None
            image_file = request.files.get('image')

            # Convert vintage to integer if possible
            try:
                vintage_int = int(vintage) if vintage else None
            except ValueError:
                flash('Vintage must be a four‑digit year.', 'error')
                return redirect(url_for('add_wine'))

            # Duplicate detection
            if full_name and vintage_int:
                if Wine.query.filter_by(full_name=full_name, vintage=vintage_int).first():
                    flash('This wine already exists in your cellar.', 'error')
                    return redirect(url_for('add_wine'))

            # Save image if provided
            image_path = None
            if image_file and image_file.filename:
                if not allowed_file(image_file.filename):
                    flash('Invalid image type. Only PNG, JPG and JPEG are permitted.', 'error')
                    return redirect(url_for('add_wine'))
                filename = secure_filename(image_file.filename)
                upload_dir = os.path.join(app.root_path, 'static', 'uploads')
                os.makedirs(upload_dir, exist_ok=True)
                image_path = os.path.join('static', 'uploads', filename)
                full_save_path = os.path.join(app.root_path, image_path)
                try:
                    image_file.save(full_save_path)
                except Exception as exc:
                    flash(f'Failed to save image: {exc}', 'error')
                    return redirect(url_for('add_wine'))

            # Persist the new wine
            wine = Wine(
                full_name=full_name,
                country_region=country_region,
                vintage=vintage_int,
                drinking_window=drinking_window,
                peak_year=peak_year,
                food_pairing_notes=food_pairing_notes,
                meal=meal,
                style=style,
                grapes=grapes,
                image_path=image_path,
                consumed=False
            )
            db.session.add(wine)
            db.session.commit()
            flash('Wine added successfully.', 'success')
            return redirect(url_for('index'))

        return render_template('add_wine.html')

    @app.route('/extract', methods=['POST'])
    def extract():
        """
        Accept an uploaded image and attempt to parse out wine details. This
        endpoint is designed to be called asynchronously from the add_wine
        form. When extraction fails, the response contains null values for
        fields that could not be derived. The client can then decide how to
        populate the form.
        """
        image_file = request.files.get('image')
        if not image_file or not image_file.filename:
            return jsonify({'error': 'No image uploaded.'}), 400
        if not allowed_file(image_file.filename):
            return jsonify({'error': 'Invalid image type.'}), 400
        filename = secure_filename(image_file.filename)
        temp_dir = os.path.join(app.root_path, 'static', 'uploads', 'temp')
        os.makedirs(temp_dir, exist_ok=True)
        temp_path = os.path.join(temp_dir, filename)
        try:
            image_file.save(temp_path)
            result = extract_wine_details(temp_path)
        except Exception as exc:
            return jsonify({'error': f'Extraction failed: {exc}'}), 500
        finally:
            # Cleanup the temporary file; we do not need to keep extraction
            # intermediates around
            try:
                os.remove(temp_path)
            except OSError:
                pass
        return jsonify(result)

    @app.route('/consume/<int:wine_id>', methods=['POST'])
    def consume_wine(wine_id):
        """
        Mark a wine as consumed with a single user‑provided note. If the wine
        is already consumed, an error message is returned. Notes exceeding
        500 characters are rejected.
        """
        wine = Wine.query.get_or_404(wine_id)
        if wine.consumed:
            flash('This wine has already been marked as consumed.', 'error')
            return redirect(url_for('index'))
        note = request.form.get('note', '').strip()
        if len(note) > 500:
            flash('Note must be 500 characters or fewer.', 'error')
            return redirect(url_for('index'))
        wine.consumption_note = note or None
        wine.consumed = True
        wine.consumption_timestamp = datetime.utcnow()
        db.session.commit()
        flash('Wine marked as consumed.', 'success')
        return redirect(url_for('index'))

    def allowed_file(filename):
        """
        Validate the extension of an uploaded file. Only basic image types are
        accepted. Filenames are not trusted and should always be sanitised
        using Werkzeug's secure_filename before storage.
        """
        return '.' in filename and filename.rsplit('.', 1)[1].lower() in {'png', 'jpg', 'jpeg'}

    # Werkzeug's secure_filename is used to generate safe filenames
    from werkzeug.utils import secure_filename


class Wine(db.Model):
    """
    Database model representing a bottle in the user's cellar. Many fields
    are optional to accommodate incomplete information. A consumption flag
    tracks whether the bottle has been drunk, with a corresponding note.
    """
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(255), nullable=True)
    country_region = db.Column(db.String(255), nullable=True)
    vintage = db.Column(db.Integer, nullable=True)
    drinking_window = db.Column(db.String(255), nullable=True)
    peak_year = db.Column(db.String(255), nullable=True)
    food_pairing_notes = db.Column(db.String(1024), nullable=True)
    meal = db.Column(db.String(255), nullable=True)
    style = db.Column(db.String(255), nullable=True)
    grapes = db.Column(db.String(255), nullable=True)
    image_path = db.Column(db.String(255), nullable=True)
    consumed = db.Column(db.Boolean, default=False, nullable=False)
    consumption_note = db.Column(db.String(500), nullable=True)
    consumption_timestamp = db.Column(db.DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<Wine {self.full_name} {self.vintage or ''}>"


# Initialise the SQLAlchemy database object outside of the factory so that it
# can be imported by modules like the model and routes.
db = SQLAlchemy()


if __name__ == '__main__':
    application = create_app()
    # Run on all interfaces; in production a WSGI server like Gunicorn
    # should be used instead. Use port 5000 for local development.
    application.run(debug=True, host='0.0.0.0', port=5000)