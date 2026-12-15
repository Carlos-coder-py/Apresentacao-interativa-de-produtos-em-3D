@echo off
REM ============================================================
REM  Inicia a apresentação em modo quiosque e a reinicia
REM  automaticamente se ela fechar por erro.
REM  Para sair de vez: Ctrl + Shift + Q na apresentação.
REM
REM  Para abrir junto com o Windows: Win + R, digite
REM  shell:startup e coloque um atalho deste arquivo na pasta.
REM ============================================================

cd /d "%~dp0"

set PYTHON=python
REM Procura o ambiente virtual na pasta do projeto ou uma pasta acima.
if exist "..\.venv\Scripts\python.exe" set PYTHON=..\.venv\Scripts\python.exe
if exist ".venv\Scripts\python.exe" set PYTHON=.venv\Scripts\python.exe

:inicio
"%PYTHON%" main.py --quiosque
if %errorlevel%==0 goto fim

echo.
echo A apresentacao fechou com erro (codigo %errorlevel%).
echo Reiniciando em 5 segundos... (feche esta janela para cancelar)
timeout /t 5 /nobreak >nul
goto inicio

:fim
