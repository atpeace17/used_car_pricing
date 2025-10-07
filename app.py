import os
import csv
import logging
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, abort
from config import Config
from scraper import IAucScraper, DataProcessor

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # ログ設定
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)

    # ダウンロード用ディレクトリを作成
    download_dir = os.path.join(app.root_path, 'downloads')
    os.makedirs(download_dir, exist_ok=True)

    @app.route('/')
    def index():
        # 最後のスクレイピング時刻とか車両数とかの情報を表示用に用意
        # 実際のアプリケーションではデータベースから取得
        return render_template('index.html',
                             last_scrape=None,
                             vehicle_count=0)

    @app.route('/health')
    def health():
        return {"status": "healthy"}, 200

    @app.route('/scrape', methods=['GET', 'POST'])
    def scrape():
        if request.method == 'GET':
            return render_template('scrape.html')

        try:
            # フォームデータを取得
            cookie_string = request.form.get('cookie_string', '').strip()
            max_vehicles = request.form.get('max_vehicles', '')
            export_csv = request.form.get('export_csv') == 'on'

            if not cookie_string:
                flash('Cookieデータを入力してください。', 'error')
                return render_template('scrape.html')

            # 最大車両数の処理
            max_vehicles_int = None
            if max_vehicles and max_vehicles.isdigit():
                max_vehicles_int = int(max_vehicles)
                if max_vehicles_int <= 0:
                    max_vehicles_int = None

            logger.info(f"スクレイピング開始: max_vehicles={max_vehicles_int}")

            # スクレイピング実行
            scraper = IAucScraper(cookie_string)
            raw_results = scraper.scrape_all_vehicles(max_vehicles=max_vehicles_int)

            # データ処理
            processed_results = DataProcessor.process_scraped_data(raw_results)

            csv_file = None
            if export_csv and processed_results:
                # CSVファイル作成
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                csv_filename = f'iauc_results_{timestamp}.csv'
                csv_path = os.path.join(download_dir, csv_filename)

                with open(csv_path, 'w', newline='', encoding='utf-8-sig') as csvfile:
                    if processed_results:
                        fieldnames = processed_results[0].keys()
                        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                        writer.writeheader()
                        writer.writerows(processed_results)

                csv_file = csv_filename
                logger.info(f"CSVファイル作成: {csv_filename}")

            flash(f'スクレイピングが完了しました。{len(processed_results)}件のデータを取得しました。', 'success')

            return render_template('scrape.html',
                                 results=processed_results,
                                 csv_file=csv_file,
                                 cookie_string=cookie_string,
                                 max_vehicles=max_vehicles)

        except Exception as e:
            logger.error(f"スクレイピングエラー: {str(e)}")
            flash(f'エラーが発生しました: {str(e)}', 'error')
            return render_template('scrape.html',
                                 cookie_string=request.form.get('cookie_string', ''),
                                 max_vehicles=request.form.get('max_vehicles', ''))

    @app.route('/download/<filename>')
    def download_file(filename):
        try:
            download_dir = os.path.join(app.root_path, 'downloads')
            file_path = os.path.join(download_dir, filename)

            if not os.path.exists(file_path):
                abort(404)

            return send_file(file_path, as_attachment=True)

        except Exception as e:
            logger.error(f"ダウンロードエラー: {str(e)}")
            abort(500)

    @app.errorhandler(404)
    def not_found(error):
        return render_template('error.html',
                             error_code=404,
                             error_message="ページが見つかりません"), 404

    @app.errorhandler(500)
    def internal_error(error):
        return render_template('error.html',
                             error_code=500,
                             error_message="内部サーバーエラーが発生しました"), 500

    return app

if __name__ == '__main__':
    app = create_app()
    app.run(debug=True, host='0.0.0.0', port=5000)