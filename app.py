from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st


REQUIRED_COLUMNS = ["Гос. номер", "Адрес"]
PLAN_SHEET_NAME = "Анализ Плана"
EXTRA_SHEET_NAME = "Внеплановые посещения"


st.set_page_config(
    page_title="Сверка маршрутов ТКО",
    page_icon="🚛",
    layout="wide",
)


@st.cache_data(show_spinner=False)
def read_uploaded_file(file_name: str, file_bytes: bytes) -> pd.DataFrame:
    """Read a CSV or Excel upload into a DataFrame."""
    suffix = Path(file_name).suffix.lower()
    buffer = BytesIO(file_bytes)

    if suffix == ".csv":
        try:
            return pd.read_csv(buffer)
        except UnicodeDecodeError:
            buffer.seek(0)
            return pd.read_csv(buffer, encoding="cp1251")

    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(buffer)

    raise ValueError("Поддерживаются только файлы CSV и Excel.")


def normalize_series(series: pd.Series, *, uppercase: bool = False) -> pd.Series:
    """Convert values to clean strings for reliable matching."""
    normalized = series.fillna("").astype(str).str.strip()
    if uppercase:
        normalized = normalized.str.upper()
    return normalized


def prepare_routes(df: pd.DataFrame, vehicle_col: str, address_col: str) -> pd.DataFrame:
    """Create a normalized route table with standard column names."""
    prepared = pd.DataFrame(
        {
            "Гос. номер": normalize_series(df[vehicle_col], uppercase=True),
            "Адрес": normalize_series(df[address_col]),
        }
    )
    return prepared[(prepared["Гос. номер"] != "") & (prepared["Адрес"] != "")].reset_index(drop=True)


def add_route_key(df: pd.DataFrame) -> pd.DataFrame:
    keyed = df.copy()
    keyed["Ключ маршрута"] = keyed["Гос. номер"] + "\u241f" + keyed["Адрес"]
    return keyed


def compare_routes(plan: pd.DataFrame, fact: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compare normalized plan and fact route pairs."""
    plan_keyed = add_route_key(plan)
    fact_keyed = add_route_key(fact)

    fact_keys = set(fact_keyed["Ключ маршрута"])
    plan_keys = set(plan_keyed["Ключ маршрута"])

    plan_result = plan_keyed.drop(columns="Ключ маршрута").copy()
    plan_result["Статус"] = plan_keyed["Ключ маршрута"].map(
        lambda key: "Посещен" if key in fact_keys else "Не посещен"
    )

    extra_visits = fact_keyed.loc[~fact_keyed["Ключ маршрута"].isin(plan_keys), ["Гос. номер", "Адрес"]].copy()
    extra_visits["Статус"] = "Вне плана"

    return plan_result, extra_visits.reset_index(drop=True)


def build_excel_report(plan_result: pd.DataFrame, extra_visits: pd.DataFrame) -> bytes:
    """Build an XLSX report with two sheets."""
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        plan_result.to_excel(writer, sheet_name=PLAN_SHEET_NAME, index=False)
        extra_visits.to_excel(writer, sheet_name=EXTRA_SHEET_NAME, index=False)
    return output.getvalue()


def render_metric_card(label: str, value: int) -> None:
    st.metric(label=label, value=f"{value:,}".replace(",", " "))


def render_mapping_selectboxes(plan_df: pd.DataFrame, fact_df: pd.DataFrame) -> tuple[str, str, str, str]:
    plan_columns = list(plan_df.columns)
    fact_columns = list(fact_df.columns)

    st.subheader("Настройка колонок")
    st.caption("Выберите, где в каждом файле находятся госномер и адрес контейнерной площадки.")

    left, right = st.columns(2)
    with left:
        st.markdown("**План**")
        plan_vehicle_col = st.selectbox("Гос. номер в плане", plan_columns, key="plan_vehicle_col")
        plan_address_col = st.selectbox("Адрес в плане", plan_columns, key="plan_address_col")
    with right:
        st.markdown("**Факт**")
        fact_vehicle_col = st.selectbox("Гос. номер в факте", fact_columns, key="fact_vehicle_col")
        fact_address_col = st.selectbox("Адрес в факте", fact_columns, key="fact_address_col")

    return plan_vehicle_col, plan_address_col, fact_vehicle_col, fact_address_col


def main() -> None:
    st.title("Автоматическая сверка маршрутов ТКО")
    st.caption("Корпоративный дашборд для сравнения плановых адресов с выгрузкой «Телематик».")

    upload_tab, mapping_tab, results_tab = st.tabs(["1. Загрузка файлов", "2. Настройка колонок", "3. Результаты"])

    with upload_tab:
        st.subheader("Загрузка данных")
        st.write("Загрузите два файла в формате CSV или XLSX: план контрагента и фактическую выгрузку из «Телематик».")
        upload_left, upload_right = st.columns(2)
        with upload_left:
            plan_file = st.file_uploader("План", type=["csv", "xlsx", "xls"], key="plan_file")
        with upload_right:
            fact_file = st.file_uploader("Факт", type=["csv", "xlsx", "xls"], key="fact_file")

    if not plan_file or not fact_file:
        with results_tab:
            st.info("Загрузите файлы «План» и «Факт», чтобы перейти к настройке и результатам.")
        return

    try:
        plan_df = read_uploaded_file(plan_file.name, plan_file.getvalue())
        fact_df = read_uploaded_file(fact_file.name, fact_file.getvalue())
    except Exception as exc:
        st.error(f"Не удалось прочитать файл: {exc}")
        return

    with mapping_tab:
        st.success("Файлы успешно загружены. Заголовки колонок считаны автоматически.")
        st.write(f"План: {len(plan_df)} строк. Факт: {len(fact_df)} строк.")
        selected_columns = render_mapping_selectboxes(plan_df, fact_df)

    plan_vehicle_col, plan_address_col, fact_vehicle_col, fact_address_col = selected_columns

    with results_tab:
        st.subheader("Результаты сверки")
        normalized_plan = prepare_routes(plan_df, plan_vehicle_col, plan_address_col)
        normalized_fact = prepare_routes(fact_df, fact_vehicle_col, fact_address_col)
        plan_result, extra_visits = compare_routes(normalized_plan, normalized_fact)

        vehicle_options = ["Все госномера"] + sorted(
            set(plan_result["Гос. номер"]).union(extra_visits["Гос. номер"])
        )
        selected_vehicle = st.selectbox("Фильтр по госномеру", vehicle_options)

        filtered_plan = plan_result
        filtered_extra = extra_visits
        if selected_vehicle != "Все госномера":
            filtered_plan = plan_result[plan_result["Гос. номер"] == selected_vehicle]
            filtered_extra = extra_visits[extra_visits["Гос. номер"] == selected_vehicle]

        total_plan = len(filtered_plan)
        visited = int((filtered_plan["Статус"] == "Посещен").sum())
        missed = int((filtered_plan["Статус"] == "Не посещен").sum())
        extra_count = len(filtered_extra)

        metric_1, metric_2, metric_3, metric_4 = st.columns(4)
        with metric_1:
            render_metric_card("Всего адресов в плане", total_plan)
        with metric_2:
            render_metric_card("Посещено по плану", visited)
        with metric_3:
            render_metric_card("Не посещено", missed)
        with metric_4:
            render_metric_card("Посещено ВНЕ плана", extra_count)

        st.divider()
        st.markdown("**Детализация плана**")
        st.dataframe(filtered_plan, use_container_width=True, hide_index=True)

        st.markdown("**Внеплановые посещения**")
        st.dataframe(filtered_extra, use_container_width=True, hide_index=True)

        report_bytes = build_excel_report(filtered_plan, filtered_extra)
        st.download_button(
            "Скачать итоговый отчет",
            data=report_bytes,
            file_name="itogovy_otchet_sverki_tko.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


if __name__ == "__main__":
    main()
