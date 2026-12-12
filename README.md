# CleanPressure 洁净室压差漂移与放行台

## 本机验证

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
PYTHONPATH=src python3 -m cleanpressure demo
PYTHONPATH=src python3 -m cleanpressure bench --items 2000
PYTHONPATH=src python3 -m cleanpressure fuzz --iterations 40
```

Python 3.11，无第三方依赖，HTTP 默认 24631。系统用主表减走廊参考形成压差，再与便携参考对拍。D 缺参考时分区策略只放行 A/B/C，整套策略全封闭；同一释放计划不能重复开门。

## 可选容器

```bash
docker compose up --build
docker compose exec -T app env PYTHONPATH=/app/src python3 -m unittest discover -s tests -p "test_*.py" -v
docker compose down --remove-orphans
```
