Attribute VB_Name = "ZaikoMatomete"
Option Explicit

' ポケカ在庫管理: 在庫台帳で選んだ行を、まとめて PSA 提出 / 売却登録 する
' 使い方: 在庫台帳で行を選ぶ(Ctrl を押しながらクリックで複数。絞り込み中でも可)→ ボタンを押す

Private Const SH_LEDGER As String = "在庫台帳"
Private Const SH_PSA As String = "PSA提出"
Private Const SH_SET As String = "設定"
Private Const ROW0 As Long = 3
Private Const C_ID As Long = 1, C_STATE As Long = 2, C_NAME As Long = 5, C_COST As Long = 8
' 列番号は「過去の鑑定費」(K 列)がある形のもの。K 列が無い古い形のファイルでは、LayoutOk が止める
Private Const C_SUB As Long = 12, C_GRADE As Long = 14
Private Const C_SOLDON As Long = 16, C_CH As Long = 17, C_PRICE As Long = 18, C_FEE As Long = 19, C_SHIP As Long = 20
Private Const SET_LAST As Long = 45

' 見出し(2 行目)が、このマクロの列番号と合っているかを確かめる。合っていなければ何も書き込まない
Private Function LayoutOk(ws As Worksheet) As Boolean
    If CStr(ws.Cells(2, C_NAME).Value) = "カード名" And CStr(ws.Cells(2, C_SUB).Value) = "提出ID" _
        And CStr(ws.Cells(2, C_SOLDON).Value) = "売却日" And CStr(ws.Cells(2, C_PRICE).Value) = "販売金額" Then
        LayoutOk = True
    Else
        MsgBox "「" & SH_LEDGER & "」の列の並びが、このマクロの想定と違います(提出ID が L 列、販売金額が R 列の形が対象)。何も変更していません。", vbExclamation
    End If
End Function

' 選ばれている行(見えている行だけ・カード名が入っている行だけ)を、上から順に集める
Private Function PickedRows() As Collection
    Dim res As New Collection, seen As Object, a As Range, r As Range, n As Long
    Dim ws As Worksheet, arr() As Long, i As Long, j As Long, t As Long, cnt As Long
    Set seen = CreateObject("Scripting.Dictionary")
    Set PickedRows = res
    If ActiveSheet.Name <> SH_LEDGER Then
        MsgBox "「" & SH_LEDGER & "」シートで行を選んでから押してください。", vbExclamation
        Exit Function
    End If
    If TypeName(Selection) <> "Range" Then Exit Function
    Set ws = ActiveSheet
    If Not LayoutOk(ws) Then Exit Function
    Dim zone As Range, part As Range
    Set zone = ws.Range(ws.Rows(ROW0), ws.Rows(ROW0 + 3999))
    For Each a In Selection.Areas
        Set part = Intersect(a, zone)
        If Not part Is Nothing Then
        For Each r In part.Rows
            n = r.Row
            If n >= ROW0 And Not seen.Exists(n) Then
                If Not ws.Rows(n).Hidden Then
                    If Len(Trim$(CStr(ws.Cells(n, C_NAME).Value))) > 0 Then seen.Add n, True
                End If
            End If
            If seen.Count > 2000 Then Exit For
        Next r
        End If
    Next a
    cnt = seen.Count
    If cnt = 0 Then
        MsgBox "カード名の入っている行が選ばれていません。", vbExclamation
        Exit Function
    End If
    ReDim arr(1 To cnt)
    i = 0
    Dim k As Variant
    For Each k In seen.keys
        i = i + 1: arr(i) = CLng(k)
    Next k
    For i = 1 To cnt - 1
        For j = i + 1 To cnt
            If arr(j) < arr(i) Then t = arr(i): arr(i) = arr(j): arr(j) = t
        Next j
    Next i
    For i = 1 To cnt
        res.Add arr(i)
    Next i
End Function

Private Function AskDate(prompt As String, ByRef d As Date) As Boolean
    Dim s As String
    s = InputBox(prompt & vbCrLf & "(例: " & Format$(Date, "yyyy/m/d") & ")", "日付", Format$(Date, "yyyy/m/d"))
    If Len(s) = 0 Then Exit Function
    If Not IsDate(s) Then
        MsgBox "日付として読めませんでした。何も変更していません。", vbExclamation
        Exit Function
    End If
    d = CDate(s): AskDate = True
End Function

' 設定シートの一覧(見出しが title の列)から番号で選ばせる。直接の文字入力も受け付ける
Private Function AskFromList(title As String, prompt As String, ByRef picked As String) As Boolean
    Dim ws As Worksheet, c As Long, r As Long, items As New Collection, msg As String, s As String, i As Long
    Set ws = ThisWorkbook.Worksheets(SH_SET)
    For c = 1 To 20
        If CStr(ws.Cells(5, c).Value) = title Then
            For r = 6 To SET_LAST
                If Len(Trim$(CStr(ws.Cells(r, c).Value))) > 0 Then items.Add CStr(ws.Cells(r, c).Value)
            Next r
            Exit For
        End If
    Next c
    msg = prompt & vbCrLf
    For i = 1 To items.Count
        msg = msg & vbCrLf & i & " : " & items(i)
    Next i
    msg = msg & vbCrLf & vbCrLf & "番号か、そのままの名前を入れてください。"
    s = Trim$(InputBox(msg, title))
    If Len(s) = 0 Then Exit Function
    If IsNumeric(s) Then
        If CLng(s) >= 1 And CLng(s) <= items.Count Then s = items(CLng(s))
    End If
    picked = s: AskFromList = True
End Function

' ---------- まとめて PSA に提出 ----------
Public Sub BulkSubmitPSA()
    Dim picked As Collection, ws As Worksheet, ps As Worksheet, v As Variant
    Dim ok As New Collection, skipped As Long, r As Long, last As Long
    Dim msg As String, ids As New Collection, s As String, subId As String, isNew As Boolean
    Dim d As Date, plan As String, i As Long, newRow As Long

    Set picked = PickedRows()
    If picked.Count = 0 Then Exit Sub
    Set ws = ThisWorkbook.Worksheets(SH_LEDGER)
    Set ps = ThisWorkbook.Worksheets(SH_PSA)
    For Each v In picked
        If Len(CStr(ws.Cells(v, C_SUB).Value)) = 0 And Len(CStr(ws.Cells(v, C_PRICE).Value)) = 0 Then
            ok.Add v
        Else
            skipped = skipped + 1
        End If
    Next v
    If ok.Count = 0 Then
        MsgBox "選んだ行は、すでに提出済みか売却済みです。何も変更していません。", vbExclamation
        Exit Sub
    End If

    ' まだ返却されていない提出を候補に出す
    last = ps.Cells(ps.Rows.Count, 1).End(xlUp).Row
    msg = ok.Count & "枚を提出に入れます。" & vbCrLf & vbCrLf & "0 : 新しい提出を作る"
    For r = ROW0 To last
        If Len(CStr(ps.Cells(r, 1).Value)) > 0 And Len(CStr(ps.Cells(r, 12).Value)) = 0 Then
            ids.Add CStr(ps.Cells(r, 1).Value)
            msg = msg & vbCrLf & ids.Count & " : " & CStr(ps.Cells(r, 1).Value)
        End If
        If ids.Count >= 15 Then Exit For
    Next r
    s = Trim$(InputBox(msg & vbCrLf & vbCrLf & "番号を入れてください。", "まとめてPSA提出", "0"))
    If Len(s) = 0 Then Exit Sub
    If Not IsNumeric(s) Then
        MsgBox "番号で入れてください。何も変更していません。", vbExclamation
        Exit Sub
    End If
    If CLng(s) = 0 Then
        isNew = True
        If Not AskDate("提出日を入れてください。", d) Then Exit Sub
        If Not AskFromList("プラン", "プランを選んでください。", plan) Then Exit Sub
        subId = Trim$(InputBox("提出IDを決めてください(あとで注文番号などは「PSA提出」シートに入れます)。", "提出ID", Format$(d, "mmdd") & plan))
        If Len(subId) = 0 Then Exit Sub
        For r = ROW0 To last
            If CStr(ps.Cells(r, 1).Value) = subId Then
                MsgBox "同じ提出IDがすでにあります。別の名前にしてください。何も変更していません。", vbExclamation
                Exit Sub
            End If
        Next r
    ElseIf CLng(s) >= 1 And CLng(s) <= ids.Count Then
        subId = ids(CLng(s))
    Else
        MsgBox "その番号はありません。何も変更していません。", vbExclamation
        Exit Sub
    End If

    msg = ok.Count & "枚を「" & subId & "」に入れます。"
    If skipped > 0 Then msg = msg & vbCrLf & "(提出済み・売却済みの " & skipped & "行は飛ばします)"
    If MsgBox(msg & vbCrLf & "よろしいですか。", vbOKCancel + vbQuestion, "確認") <> vbOK Then Exit Sub

    If isNew Then
        newRow = ROW0
        Do While Len(CStr(ps.Cells(newRow, 1).Value)) > 0
            newRow = newRow + 1
        Loop
        ps.Cells(newRow, 1).Value = subId
        ps.Cells(newRow, 2).Value = d
        ps.Cells(newRow, 4).Value = plan
    End If
    For Each v In ok
        ws.Cells(v, C_SUB).Value = subId
    Next v
    MsgBox ok.Count & "枚を「" & subId & "」に入れました。" & vbCrLf & "鑑定料などは「PSA提出」シートに入れてください。", vbInformation
End Sub

' ---------- まとめて売却 ----------
Public Sub BulkSell()
    Dim picked As Collection, ws As Worksheet, v As Variant, ok As New Collection, skipped As Long
    Dim d As Date, ch As String, s As String, mode As Long, rate As Double, ship As Double
    Dim total As Double, sumCost As Double, price() As Double, i As Long, rest As Double, msg As String

    Set picked = PickedRows()
    If picked.Count = 0 Then Exit Sub
    Set ws = ThisWorkbook.Worksheets(SH_LEDGER)
    For Each v In picked
        If Len(CStr(ws.Cells(v, C_PRICE).Value)) = 0 Then ok.Add v Else skipped = skipped + 1
    Next v
    If ok.Count = 0 Then
        MsgBox "選んだ行は、すでに売却済みです。何も変更していません。", vbExclamation
        Exit Sub
    End If
    If Not AskDate(ok.Count & "枚の売却を登録します。売却日を入れてください。", d) Then Exit Sub
    If Not AskFromList("販売経路", "販売経路を選んでください。", ch) Then Exit Sub

    s = Trim$(InputBox("販売金額の入れ方を選んでください。" & vbCrLf & vbCrLf & _
        "1 : 1枚ずつ金額を入れる" & vbCrLf & _
        "2 : 合計金額を入れて、購入金額の比で割り振る" & vbCrLf & _
        "3 : 全部同じ金額", "販売金額", "1"))
    If s <> "1" And s <> "2" And s <> "3" Then Exit Sub
    mode = CLng(s)
    ReDim price(1 To ok.Count)

    If mode = 1 Then
        For i = 1 To ok.Count
            v = ok(i)
            s = Trim$(InputBox("(" & i & "/" & ok.Count & ") " & ws.Cells(v, C_ID).Value & vbCrLf & _
                ws.Cells(v, C_NAME).Value & "  " & ws.Cells(v, C_GRADE).Value & vbCrLf & _
                "購入金額: " & Format$(Val(ws.Cells(v, C_COST).Value), "#,##0") & "円" & vbCrLf & vbCrLf & _
                "販売金額(円)を入れてください。", "販売金額"))
            If Len(s) = 0 Or Not IsNumeric(s) Then
                MsgBox "中止しました。何も変更していません。", vbExclamation
                Exit Sub
            End If
            price(i) = CDbl(s)
        Next i
    ElseIf mode = 2 Then
        s = Trim$(InputBox(ok.Count & "枚の販売金額の合計(円)を入れてください。", "販売金額の合計"))
        If Len(s) = 0 Or Not IsNumeric(s) Then Exit Sub
        total = CDbl(s)
        For i = 1 To ok.Count
            sumCost = sumCost + Val(ws.Cells(ok(i), C_COST).Value)
        Next i
        rest = total
        For i = 1 To ok.Count
            If i = ok.Count Then
                price(i) = rest
            ElseIf sumCost > 0 Then
                price(i) = Int(total * Val(ws.Cells(ok(i), C_COST).Value) / sumCost)
            Else
                price(i) = Int(total / ok.Count)
            End If
            rest = rest - price(i)
        Next i
    Else
        s = Trim$(InputBox("1枚あたりの販売金額(円)を入れてください。", "販売金額"))
        If Len(s) = 0 Or Not IsNumeric(s) Then Exit Sub
        For i = 1 To ok.Count
            price(i) = CDbl(s)
        Next i
    End If

    s = Trim$(InputBox("販売手数料の率(%)を入れてください。手数料がなければ 0 のままで。" & vbCrLf & "(例: メルカリなら 10)", "販売手数料", "0"))
    If Len(s) = 0 Or Not IsNumeric(s) Then Exit Sub
    rate = CDbl(s) / 100
    s = Trim$(InputBox("この売却でかかった送料の合計(円)を入れてください。なければ 0 のままで。" & vbCrLf & "(最初の1枚の行にまとめて入れます)", "売却送料", "0"))
    If Len(s) = 0 Or Not IsNumeric(s) Then Exit Sub
    ship = CDbl(s)

    total = 0
    For i = 1 To ok.Count
        total = total + price(i)
    Next i
    msg = ok.Count & "枚を売却済みにします。" & vbCrLf & "売却日: " & Format$(d, "yyyy/m/d") & " / 販売経路: " & ch & vbCrLf & _
        "販売金額の合計: " & Format$(total, "#,##0") & "円"
    If skipped > 0 Then msg = msg & vbCrLf & "(売却済みの " & skipped & "行は飛ばします)"
    If MsgBox(msg & vbCrLf & "よろしいですか。", vbOKCancel + vbQuestion, "確認") <> vbOK Then Exit Sub

    For i = 1 To ok.Count
        v = ok(i)
        ws.Cells(v, C_SOLDON).Value = d
        ws.Cells(v, C_CH).Value = ch
        ws.Cells(v, C_PRICE).Value = price(i)
        If rate > 0 Then ws.Cells(v, C_FEE).Value = Int(price(i) * rate)
        If i = 1 And ship > 0 Then ws.Cells(v, C_SHIP).Value = ship
    Next i
    MsgBox ok.Count & "枚の売却を登録しました。", vbInformation
End Sub

' ---------- 在庫台帳にボタンを置く(最初に1回だけ実行) ----------
Public Sub MakeButtons()
    Dim ws As Worksheet, b As Object, names As Variant, subs As Variant, i As Long, x As Double
    Set ws = ThisWorkbook.Worksheets(SH_LEDGER)
    names = Array("選んだ行をPSAに提出", "選んだ行を売却登録")
    subs = Array("BulkSubmitPSA", "BulkSell")
    On Error Resume Next
    ws.Buttons("btnPsa").Delete
    ws.Buttons("btnSell").Delete
    On Error GoTo 0
    ws.Rows(1).RowHeight = 30
    x = 4
    For i = 0 To 1
        Set b = ws.Buttons.Add(x + i * 170, 3, 160, 24)
        b.Caption = names(i)
        b.OnAction = subs(i)
        b.Name = IIf(i = 0, "btnPsa", "btnSell")
    Next i
    MsgBox "在庫台帳の左上にボタンを2つ置きました。", vbInformation
End Sub
