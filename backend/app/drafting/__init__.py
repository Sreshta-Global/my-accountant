"""Replies to notices, written with an AI that staff open with their own login.

  notices  what the work tracker sends, and the approved reply it takes back
  extract  the text of a file, read on this server
  mask     private details become codes such as [CLIENT], and codes become the details again
  pack     the instructions and the clean text that staff take to the AI
  doc      the reply as simple HTML, Word and PDF
  cite     sections and judgments in the reply, to be checked by a person

This app never calls an AI and never sends anything to one.
"""
