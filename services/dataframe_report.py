from datetime import datetime, timezone
from io import BytesIO

from matplotlib.axes import Axes
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
import pandas as pd
from fpdf import FPDF  # noqa

from schemas import DocumentTheme

pd.set_option('display.precision', 4)


class DataFrameReport(FPDF):

    def __init__(self, dpi: int = 200, theme: DocumentTheme = DocumentTheme.LIGHT, show_time: bool = True) -> None:
        super().__init__()
        self._dpi = dpi
        self._theme = theme
        self.colors = (['#8dd3c7', '#feffb3', '#bfbbd9', '#fa8174', '#81b1d2', '#fdb462',
                        '#b3de69', '#bc82bd', '#ccebc4', '#ffed6f'] if theme == DocumentTheme.DARK else
                       ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', '#8c564b',
                        '#e377c2', '#7f7f7f', '#bcbd22', '#17becf'])
        self._show_time = show_time
        self.create_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        if theme == DocumentTheme.DARK:
            self.set_page_background((0, 0, 0))
            self.set_text_color(255, 255, 255)
            self.set_draw_color(255, 255, 255)

        self.add_font("Monospace-Unicode", style="", fname="fonts/MonospaceRegular-6ZWg.ttf")
        self.add_font("Monospace-Unicode", style="b", fname="fonts/MonospaceBold-zmP0.ttf")
        self.add_font("Monospace-Unicode", style="i", fname="fonts/MonospaceOblique-5meB.ttf")

        self.add_page()

    def header(self) -> None:
        self.set_font('Arial', 'B', 15)
        self.cell(text="Data Analysis Report", center=True)
        if self._show_time:
            self.set_font('Arial', 'I', 10)
            self.cell(0, 10, f"Generated: {self.create_time}", align="R", ln=True)
        else:
            self.ln()
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(5)

    def footer(self) -> None:
        self.set_y(-15)
        self.set_font('Arial', 'I', 10)
        self.cell(w=0, text=f'Page {self.page_no()}', align='C')

    def add_text(self, text: str = "", monospaced: bool = False, style: str = "") -> None:
        if monospaced:
            self.set_font("Monospace-Unicode", style, 14)
        else:
            self.set_font("Times", style, 14)

        self.write(text=text+"\n")

    def add_heading(self, text: str = "") -> None:
        self.ln(5)
        self.add_text(text="        " + text, style="B")
        self.ln(3)

    def add_series(self, s: pd.Series, title: str = "") -> None:
        self.add_dataframe(df=pd.DataFrame(s), title=title, col_names=False)

    def add_dataframe(self, df: pd.DataFrame, title: str = "", col_names: bool = True, max_cols: int = 4,
                      max_col_width: int = 14) -> None:
        if title:
            self.add_heading(text=title)

        def truncate_column_name(name: str, max_length: int) -> str:
            return name if len(name) <= max_length else f"{name[:max_length//2-1]}...{name[-(max_length//2-2):]}"

        df = df.rename(columns={col: truncate_column_name(str(col), max_col_width) for col in df.columns})

        for start in range(0, len(df.columns), max_cols):
            chunk = df.iloc[:, start:start + max_cols]
            self.add_text(text=chunk.to_string(header=col_names)+"\n", monospaced=True)
        self.add_text()

    def _create_figure(self, cols: int = 1, figsize: tuple = (6.4, 4.8)) -> tuple[Figure, list[Axes]]:
        figure = Figure(figsize=figsize)
        FigureCanvasAgg(figure)
        axes = figure.subplots(1, cols, squeeze=False)[0].tolist()
        self._style_figure(figure)
        for ax in axes:
            ax.set_axisbelow(True)
            ax.grid(True, color='.35' if self._theme == DocumentTheme.DARK else 'white')
        for ax in axes:
            ax.set_prop_cycle(color=self.colors)
        return figure, axes

    def _style_figure(self, figure: Figure) -> None:
        dark = self._theme == DocumentTheme.DARK
        foreground = 'white' if dark else '.15'
        background = 'black' if dark else 'white'
        figure.set_facecolor(background)
        for ax in figure.axes:
            ax.set_facecolor(background if dark else '#EAEAF2')
            ax.tick_params(colors=foreground)
            for text in [ax.title, ax.xaxis.label, ax.yaxis.label, ax.xaxis.get_offset_text(), ax.yaxis.get_offset_text()]:
                text.set_color(foreground)
            for spine in ax.spines.values():
                spine.set_edgecolor(foreground if dark else 'white')
            legend = ax.get_legend()
            if legend is not None:
                legend.get_frame().set_facecolor(background)
                legend.get_frame().set_edgecolor(foreground)
                for text in legend.get_texts():
                    text.set_color(foreground)
                legend.get_title().set_color(foreground)
        for text in figure.texts:
            text.set_color(foreground)

    def _add_figure(self, figure: Figure) -> None:
        self._style_figure(figure)
        with BytesIO() as img_buf:
            figure.savefig(img_buf, dpi=self._dpi, bbox_inches='tight', facecolor=figure.get_facecolor())
            self.image(img_buf, w=self.epw)

    def add_plot(self, plot_func: callable, title: str = None) -> None:
        figure, axes = self._create_figure()
        try:
            plot_func(axes[0])
            if title:
                axes[0].set_title(title)
            self._add_figure(figure)
        finally:
            figure.clear()
            figure.set_canvas(None)

    def _add_subplots_row(self, plot_funcs: list[callable], cols: int = 2, suptitle: str = None) -> None:
        figure, axes = self._create_figure(cols, figsize=(5 * cols, 5))
        try:
            for ax, func in zip(axes, plot_funcs):
                func(ax)
            for ax in axes[len(plot_funcs):]:
                ax.axis('off')
            if suptitle:
                figure.suptitle(suptitle, fontsize=cols*7, fontweight='bold', y=1.05)
            figure.tight_layout(pad=1.0)
            self._add_figure(figure)
        finally:
            figure.clear()
            figure.set_canvas(None)

    def add_subplots(self, plot_funcs: list[callable], cols: int = 2, suptitle: str = None) -> None:
        self._add_subplots_row(plot_funcs[:cols], cols, suptitle)
        for i in range(cols, len(plot_funcs), cols):
            self._add_subplots_row(plot_funcs[i:i + cols], cols)

    def to_bytes(self) -> BytesIO:
        return BytesIO(self.output())
